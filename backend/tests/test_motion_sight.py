"""The agent sees what it makes (sight.py): look finds an item made in the same message, "see" gives it the pictures
themselves within their limits, a render comes back with its pictures, and only notes of a picture are ever written
down. And the page writer: the strongest model, its effort, the pictures of a fix; and motion work's room to work."""

from orgs_help import org_balance  # Task 5: credits are an organization's
import asyncio
import base64
import contextvars
import io
import json

import pytest
from PIL import Image, ImageDraw

from scene import agent, claude, guardrails, media, memory, sight
from scene.agent import Agent
from scene.api import workspace

from test_agent_shots import hosted
from test_api import register



# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

def run(coro):
    return asyncio.run(coro)


def picture_file(folder, name, size=(2400, 1200), word="PELICAN"):
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (30, 60, 120))
    ImageDraw.Draw(image).text((40, 40), word, fill=(255, 255, 255))
    image.save(folder / name)
    return folder / name


def clip_file(folder, name, seconds=2):
    folder.mkdir(parents=True, exist_ok=True)
    run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration={}".format(seconds),
                      "-pix_fmt", "yuv420p", folder / name))
    return folder / name


def item(client, user_id, project, kind, name, filename, job=None):
    return client.app.state.db.run(
        "INSERT INTO generations (user_id, project_id, job_id, workflow, kind, name, filename, summary, settings, context, created) "
        "VALUES (?, ?, ?, 'edit/film', ?, ?, ?, '', '{}', '{}', 1)", (user_id, project, job, kind, name, filename))


def results(seen, tool):
    return [m for m in seen[-1] if m["role"] == "user" and m["content"].startswith("Result of {}".format(tool))]


@pytest.fixture
def module(client):
    me = register(client)
    return me, client.post("/api/projects", json={"name": "Brand"}).json()["id"]


def empty_book(monkeypatch):
    """The book as it was when the message began, before anything was made: the items below are made "since"."""
    monkeypatch.setattr(workspace.memory, "book", lambda db, user_id, project, pinned=None: [])
    async def nothing(*a, **k):
        return 0
    monkeypatch.setattr(workspace.memory, "describe_missing", nothing)


# ---------------------------------------------------------------- look finds what this message made

def test_look_opens_an_item_made_in_this_message_and_refuses_another_modules_or_users(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    still = item(client, me["id"], project, "image", "Style frame · 2 s", picture_file(folder, "s.png").name)
    elsewhere = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    theirs_here = item(client, me["id"], elsewhere, "image", "Other frame", "o.png")
    empty_book(monkeypatch)
    client.app.state.db.run("UPDATE generations SET about = 'A blue card with a white word.' WHERE id = ?", (still,))
    seen = hosted(monkeypatch, client,
                  {"tool": "look", "item": still},
                  {"tool": "look", "item": theirs_here},
                  {"tool": "look", "item": 999_999},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "check the frame", "project_id": project})
    told = [m["content"] for m in results(seen, "look")]
    assert "A blue card with a white word." in told[0]
    assert "another module" in told[1]                       # kit.refusal's words, as before
    assert told[2].endswith("That id is not in NeuralCore.")
    # another user's item is never readable, not even by its id
    client.post("/api/auth/logout")
    other = register(client, email="other@example.com")
    their_project = client.post("/api/projects", json={"name": "Theirs"}).json()["id"]
    seen = hosted(monkeypatch, client, {"tool": "look", "item": still, "op": "see"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "check the frame", "project_id": their_project})
    told = results(seen, "look")[0]
    assert "pictures" not in told and "not in NeuralCore" in told["content"] and other["id"] != me["id"]


def test_a_new_item_can_be_studied_deeply_too(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    still = item(client, me["id"], project, "image", "Frame", picture_file(folder, "d.png").name)
    empty_book(monkeypatch)
    studied = []

    async def analyse(state, user_id, entry, model=None):
        studied.append((entry["item"], memory.path_of(state, user_id, entry).is_file()))
        return {"scene": "a card", "preserve": [], "avoid": []}
    monkeypatch.setattr(workspace.memory, "analyse", analyse)
    hosted(monkeypatch, client, {"tool": "look", "item": still, "op": "deep"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "study it", "project_id": project})
    assert studied == [(still, True)]


# ---------------------------------------------------------------- the pictures themselves

def test_see_gives_the_pictures_themselves_at_full_size_and_a_clips_frames(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    wide = item(client, me["id"], project, "image", "Review sheet · beats", picture_file(folder, "w.png", (3000, 1500)).name)
    tall = item(client, me["id"], project, "video", "Motion page", clip_file(folder, "t.mp4", 2).name)
    sound = item(client, me["id"], project, "audio", "Music", "m.mp3")
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client,
                  {"tool": "look", "op": "see", "items": [wide, sound]},
                  {"tool": "look", "op": "see", "item": tall, "times": [0.5, 1.5]},
                  {"tool": "look", "op": "see", "item": tall},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "look at the render", "project_id": project})
    one, two, three = results(seen, "look")
    assert one["pictures"] == ["item {} “Review sheet · beats”, 1568×784".format(wide)]   # the long side is 1568
    assert "{}: it is a sound, not a picture or a clip".format(sound) in one["content"]
    assert '<external source="pictures">' in one["content"] and "part of the picture" in one["content"]
    assert two["pictures"] == ["item {} “Motion page” at 0.5 s of 2 s, 882×1568".format(tall),
                               "item {} “Motion page” at 1.5 s of 2 s, 882×1568".format(tall)]
    assert len(three["pictures"]) == sight.VIDEO_FRAMES and three["pictures"][0].endswith("at 0.12 s of 2 s, 882×1568")


def test_the_picture_limits_hold_and_say_so(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    ids = [item(client, me["id"], project, "image", "Sheet {}".format(n), picture_file(folder, "p{}.png".format(n), (400, 300)).name)
           for n in range(3)]
    db = client.app.state.db
    db.set_setting("guard_pictures_call", "2")
    db.set_setting("guard_pictures_message", "3")
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client,
                  {"tool": "look", "op": "see", "items": ids},
                  {"tool": "look", "op": "see", "items": ids},
                  {"tool": "look", "op": "see", "items": ids},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "look at the sheets", "project_id": project})
    one, two, three = results(seen, "look")
    assert len(one["pictures"]) == 2 and "2 of 3 pictures come with this result" in one["content"]
    assert len(two["pictures"]) == 1 and "1 of 3 pictures" in two["content"]          # the message's 3 are used up
    assert "pictures" not in three and "has had its 3 pictures already" in three["content"]
    assert guardrails.pictures_allowed(5, 0, db) == (2, guardrails.pictures_allowed(5, 0, db)[1])


# ---------------------------------------------------------------- a render comes back with its pictures

def fake_render(client, monkeypatch, me, project, made):
    """film.queue makes `made` ([(kind, name, file)]) as one job's items; the job is done at once."""
    from scene.api import film

    renders = []

    def queue(request, user, body, module=None):
        renders.append(1)
        job = "job-{}".format(len(renders))
        client.app.state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
                                "VALUES (?, ?, 'Motion page', 'edit/film', 'video', '{}', 'done', 1)", (job, me["id"]))
        for kind, name, filename in made:
            item(client, me["id"], project, kind, name, filename, job=job)
        return {"job": job, "name": "Motion page"}

    async def finished(state, job):
        return {"status": "done"}
    monkeypatch.setattr(film, "queue", queue)
    monkeypatch.setattr(workspace, "_finished", finished)


@pytest.mark.parametrize("case", ["stills", "project video", "page video", "png"])
def test_a_render_comes_back_with_its_pictures(client, monkeypatch, module, case):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    still = lambda n: ("image", "Style frame · {} s".format(n), picture_file(folder, "at{}.png".format(n), (1920, 1080)).name)
    sheet = lambda n: ("image", "Review sheet · " + n, picture_file(folder, "r-{}.jpg".format(n), (1920, 1080)).name)
    video = ("video", "Motion page", clip_file(folder, "v.mp4", 2).name)
    made = {"stills": [still(1), still(5)], "project video": [video, sheet("beats"), sheet("seams"), sheet("phone")],
            "page video": [video], "png": [("image", "Motion page", picture_file(folder, "page.png", (1080, 1080)).name)]}[case]
    fake_render(client, monkeypatch, me, project, made)
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "demo"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the motion graphics", "project_id": project})
    told = results(seen, "render_html")[0]
    notes = told.get("pictures") or []
    assert told["content"].split("\n", 2)[1].startswith("Made: item ")   # the ids first, whole
    if case == "stills":
        assert [n.split("”")[0].split("“")[1] for n in notes] == ["Style frame · 1 s", "Style frame · 5 s"]
    elif case == "project video":
        assert [n.split("”")[0].split("“")[1] for n in notes] == ["Review sheet · beats", "Review sheet · seams", "Review sheet · phone"]
    elif case == "page video":
        assert len(notes) == sight.VIDEO_FRAMES and all("Motion page" in n for n in notes)
    else:
        assert len(notes) == 1 and notes[0].endswith("“Motion page”, 1080×1080")


def test_a_cut_render_result_keeps_every_id():
    made = [{"id": n, "kind": "image", "name": "Review sheet · seam {:02d}".format(n), "context": "{}"} for n in range(1, 40)]
    long_json = json.dumps([dict(m, notes=["x" * 400]) for m in made])
    head = "Made: {}.".format("; ".join("item {} ({}, “{}”)".format(m["id"], m["kind"], m["name"]) for m in made))
    fitted = agent.fit_result(long_json, max(400, agent.TOOL_RESULT - len(head) - 600))
    text = "\n".join([head, fitted])
    assert len(text) <= agent.TOOL_RESULT and all("item {} (".format(m["id"]) in text for m in made)


# ---------------------------------------------------------------- the image block, and no picture written down

def test_a_picture_goes_to_claude_as_an_image_block_and_only_its_note_is_kept():
    data = base64.b64encode(b"\xff\xd8 a jpeg " * 50).decode("ascii")

    async def look(call):
        return sight.Seen("You see 1 picture.\n" + sight.framed_notes([{"note": "item 9 at 2 s, 1568×882"}], agent.external),
                          [{"data": data, "note": "item 9 at 2 s, 1568×882"}])

    class Entry:
        tools, called, running, heard, result_chars = {"look": look}, [], 0, 0, 8000
        context = contextvars.copy_context()
    handler = claude._handlers(Entry, ["look"])["look"]
    content = run(handler({"op": "see", "item": 9}))["content"]
    assert content[0]["type"] == "text" and "item 9 at 2 s" in content[0]["text"] and data not in content[0]["text"]
    assert content[1] == {"type": "image", "data": data, "mimeType": "image/jpeg"}
    sdk = pytest.importorskip("claude_agent_sdk")
    told = sdk.UserMessage(content=[sdk.ToolResultBlock(tool_use_id="t1", content=content)])
    monkey = claude.sdk
    claude.sdk = sdk
    try:
        story = claude._events_of(told)
    finally:
        claude.sdk = monkey
    assert story[0][0] == "tool_result" and "item 9 at 2 s" in story[0][1] and data not in json.dumps(story)


def test_a_plain_result_is_still_one_text_block():
    async def find(call):
        return "Nothing."

    class Entry:
        tools, called, running, heard, result_chars = {"find_assets": find}, [], 0, 0, 8000
        context = contextvars.copy_context()
    assert run(claude._handlers(Entry, ["find_assets"])["find_assets"]({}))["content"] == [{"type": "text", "text": "Nothing."}]


def test_a_picture_is_jpeg_with_its_long_side_at_most_1568(tmp_path):
    shown = run(sight.of_image(picture_file(tmp_path, "big.png", (4000, 1000)), "item 1"))
    with Image.open(io.BytesIO(base64.b64decode(shown["data"]))) as found:
        assert found.format == "JPEG" and found.size == (1568, 392)
    small = run(sight.of_image(picture_file(tmp_path, "small.png", (300, 200)), "item 2"))
    assert small["note"] == "item 2, 300×200"   # never made larger
    assert sight.spread(16, 8) == [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0]
    assert sight.moments([3, -1, 99, "x", 3, 1], 10) == [1.0, 3.0, 9.96]


# ---------------------------------------------------------------- the page writer

def brain(models):
    s = {"id": "claude", "name": "Claude", "url": "claude-code", "key": "", "models": models, "only": "", "cli": "claude.exe",
         "timeout": 60, "fast": "haiku", "home": "."}
    return Agent("", [s])


def test_the_page_writer_is_the_strongest_model_or_the_one_set():
    assert run(brain(["sonnet", "opus", "haiku"]).builder()) == "claude/opus"
    assert run(brain(["sonnet", "haiku"]).builder("claude/sonnet")) == "claude/sonnet"   # no Opus: the one in use
    chosen = brain(["sonnet", "opus", "haiku"])
    chosen.motion_model = "sonnet"
    assert run(chosen.builder()) == "claude/sonnet"
    chosen.motion_model = "mythos"   # not offered: the strongest
    assert run(chosen.builder()) == "claude/opus"


def test_the_page_writer_thinks_hard_with_its_own_time_and_sees_the_pictures(monkeypatch):
    runs = []

    async def fake_run(args, line, room, timeout, files=None, program=None, account=None):
        runs.append({"args": args, "timeout": timeout, "message": json.loads(line)["message"]})
        answer = {"files": [{"path": "index.html", "text": "<html></html>"}], "remove": [], "notes": "ok"}
        out = json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": answer,
                          "result": json.dumps(answer), "usage": {}})
        return type("Ran", (), {"stdout": out, "stderr": ""})()
    monkeypatch.setattr(claude, "_run", fake_run)
    writer = brain(["sonnet", "opus", "haiku"])
    built = run(writer.build_pages("the guides", "the brief", pictures=["QUJD"]))
    args = runs[0]["args"]
    assert args[args.index("--model") + 1] == "opus" and args[args.index("--effort") + 1] == agent.BUILD_EFFORT == "high"
    assert runs[0]["timeout"] == agent.BUILD_SECONDS < guardrails.TOOL_SECONDS_DEFAULT
    assert [b["type"] for b in runs[0]["message"]["content"]] == ["text", "image"] and built["model"] == "claude/opus"
    # the other small calls keep their effort: none is set for a call of its own
    run(writer.chat([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], {"type": "object"}, model="claude/opus"))
    assert "--effort" not in runs[1]["args"] and runs[1]["timeout"] == 60


def test_page_build_sends_the_pictures_of_a_fix_to_the_writer(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    sheet = item(client, me["id"], project, "image", "Review sheet · beats", picture_file(folder, "b.jpg", (1920, 1080)).name)
    music = item(client, me["id"], project, "audio", "Music", "m.mp3")
    empty_book(monkeypatch)
    asked = []

    async def fake_build(guides, message, model=None, pictures=()):
        asked.append((guides, message, list(pictures)))
        return {"files": [], "remove": ["old.md"], "notes": "Fixed.", "model": "claude/opus", "tokens": {}}
    monkeypatch.setattr(client.app.state.agent, "build_pages", fake_build)
    seen = hosted(monkeypatch, client,
                  {"tool": "page_write", "path": "demo/old.md", "value": "old"},
                  {"tool": "page_build", "path": "demo", "text": "Fix: the tagline overlaps the sun at 7 s.", "pictures": [sheet, music]},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "fix the motion graphics", "project_id": project})
    guides, message, pictures = asked[0]
    assert len(pictures) == 1 and "1. item {} “Review sheet · beats”, 1568×882".format(sheet) in message
    assert "spec.md" in guides and "BANNED by default" in guides and "look.md" in guides   # HyperFrames' look and spec
    result = json.loads(results(seen, "page_build")[0]["content"].split("\n", 1)[1])
    assert result["pictures_seen"] == 1 and str(music) in result["pictures_not_seen"][0]


# ---------------------------------------------------------------- room to work

def rounds_of(client, monkeypatch, body):
    got = {}

    async def fake_tools(system, message, workflow_ids, tools, finishing=None, model=None, rounds=0, thread=None, **kw):
        got["rounds"] = rounds
        return {"thought": "", "reply": "Fine.", "steps": [], "tokens": {}}
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", fake_tools)
    monkeypatch.setattr(client.app.state.agent, "preflight",
                        lambda *a, **k: asyncio.sleep(0, {"ready": True, "missing": [], "unsupported": [], "adaptation": "", "message": ""}))
    answer = client.post("/api/agent/plan", json=body)
    assert answer.status_code == 200, answer.text
    return got["rounds"]


def test_motion_work_gets_room_to_work_and_a_long_run_keeps_its_own(client, monkeypatch, tmp_path):
    from scene import skills
    register(client)
    monkeypatch.setattr(agent, "PREFLIGHT_CHARS", 0)
    assert rounds_of(client, monkeypatch, {"instruction": "what is a good name for a tea brand?"}) == agent.TOOL_ROUNDS == 6
    assert rounds_of(client, monkeypatch, {"instruction": "Make a 15 second kinetic typography promo"}) == agent.MOTION_ROUNDS == 24
    assert rounds_of(client, monkeypatch, {"instruction": "Make a logo reveal for Kesar Chai"}) == 24
    (tmp_path / "pm.md").write_text("---\nname: pm\nowner: Scene.ai Studio\ndescription: 'Use when the user says \"pocket motion\".'\n---\n\n# Pocket\n\n"
                                    + "A rule of the run. " * 400, encoding="utf-8")
    shipped = skills.load
    monkeypatch.setattr(skills, "load", lambda folder=None: shipped(tmp_path))
    assert rounds_of(client, monkeypatch, {"instruction": "/pm run", "run": "pm-1"}) == agent.RUN_ROUNDS == 40


# ---------------------------------------------------------------- a second pair of eyes on a film

def test_a_film_gets_a_motion_directors_p0_p1_list_once_after_its_first_whole_render(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    sheet = lambda n: ("image", "Review sheet · " + n, picture_file(folder, "r-{}.jpg".format(n), (1920, 1080)).name)
    fake_render(client, monkeypatch, me, project, [("video", "Motion page", clip_file(folder, "v.mp4", 2).name), sheet("beats"), sheet("phone")])
    empty_book(monkeypatch)
    asked = []

    async def second_opinion(about, pictures=(), labels=(), model=None, purpose="second_opinion", metadata=None, system=None, most=2000):
        asked.append({"about": about, "pictures": len(pictures), "labels": list(labels), "purpose": purpose, "metadata": metadata,
                      "system": system, "most": most})
        return {"critique": "P0 · t=7.2s · PUNE. · the sun covers the U -> move the sun below the word · keep the size", "model": "claude/opus",
                "tokens": {"prompt": 900, "answer": 60}}
    monkeypatch.setattr(client.app.state.agent, "second_opinion", second_opinion)
    balance = org_balance(client)
    seen = hosted(monkeypatch, client,
                  {"tool": "page_write", "path": "launch/spec.md", "value": "LOOK: screenprint. BANNED: glow."},
                  {"tool": "render_html", "project": "launch"},
                  {"tool": "render_html", "project": "launch"},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the motion graphics", "project_id": project})
    first, second = [m["content"] for m in results(seen, "render_html")]
    assert len(asked) == 1   # once a film
    one = asked[0]
    assert one["purpose"] == agent.AUTO_OPINION and one["metadata"]["charged"] is False   # the studio's own: it pays
    assert one["system"].startswith(agent.MOTION_REVIEW) and "P0" in one["system"] and "## 2. What to look for" in one["system"]
    assert "A fresh pair of eyes" not in one["system"] and one["most"] == agent.MOTION_REVIEW_CHARS
    assert "BANNED: glow." in one["about"] and one["pictures"] == 2 and "Review sheet · beats" in one["labels"][0]
    assert "the sun covers the U" in first and "the sun covers the U" not in second
    kept = workspace.pages.read(workspace.pages.root(client.app.state.assets_dir.parent, me["id"], project), "launch/" + workspace.OPINION_FILE)[1]
    assert "the sun covers the U" in kept
    assert org_balance(client) == balance   # never charged to the user


def test_the_motion_directors_review_follows_the_automatic_review_switch(client, monkeypatch, module):
    me, project = module
    folder = client.app.state.outputs.folder(me["id"])
    fake_render(client, monkeypatch, me, project, [("video", "Motion page", clip_file(folder, "v.mp4", 2).name),
                                                   ("image", "Review sheet · beats", picture_file(folder, "r.jpg").name)])
    empty_book(monkeypatch)
    client.app.state.db.set_setting("creative_auto_review", "off")
    asked = []

    async def second_opinion(*a, **k):
        asked.append(k)
        return {"critique": "x", "model": "claude/opus", "tokens": {}}
    monkeypatch.setattr(client.app.state.agent, "second_opinion", second_opinion)
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "launch"}, {"tool": "finish", "reply": "Done.", "steps": []})
    plan = client.post("/api/agent/plan", json={"instruction": "render the motion graphics", "project_id": project}).json()
    assert asked == [] and any(e.get("text") == "Skipped the automatic review" for e in plan["activity"])   # Task 38: plain words
    assert results(seen, "render_html")[0]["pictures"]   # the agent still sees its sheets
