"""Task 59 (56-ad-endings-designed.md): an ad ends with a designed ending, never a plain card by default.

1. One cut: the plan's shots, then the takes it names, then an ending video (uses slot "end").
2. A "page" step renders a page project after the shot it plays (the ending's plate); the cut ends on it.
3. In an Ad film or Reel run, a cut with a built-in card is sent back once, unless a plain card was asked for or the
   brief says Draft; never outside such a run.
4. The rule text says the cards are the plain house style.
5. brand is offered in an Ad film run with tool search off; the other motion tools from stage 10.
6. How the title and ending were made is kept (plan step, item details and context, the console's run).
7. The last look at a cut has three frames of its ending.

The model is always faked: no paid call is made."""

import asyncio
import json

import pytest

from scene import agent, media, pages, plans, sight
from test_agent_conversation import STEP, model
from test_api import made_by, register
from test_skills_37b import turn
from orgs_help import quick_id

pytestmark = pytest.mark.usefixtures("in_quick")


def clip(client, user_id, name, colour, seconds=1, project=None, workflow="video/@seedance_2_5", settings="{}"):
    """A real little video in the library (ffmpeg's test colours), its id."""
    folder = client.app.state.outputs.folder(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color={}:s=64x64:r=24:d={}".format(colour, seconds),
                              "-pix_fmt", "yuv420p", folder / (name + ".mp4")))
    return client.app.state.db.run(
        "INSERT INTO generations (user_id, project_id, workflow, kind, name, filename, summary, settings, context, created) "
        "VALUES (?, ?, ?, 'video', ?, ?, '', ?, '{}', 1)", (user_id, project, workflow, name, name + ".mp4", settings))


def page_project(client, user_id, project, name="ember-end", seconds=3):
    folder = pages.root(client.app.state.assets_dir.parent, user_id, project) / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text('<div data-composition-id="root" data-width="720" data-height="1280" data-duration="{}">'
                                       '<video src="assets/plate.mp4"></video></div>'.format(seconds), encoding="utf-8")
    return folder


SHOTS = [dict(STEP, name="Shot %d" % n) for n in (1, 2, 3)]
CUT = {"tool": "assemble", "workflow": "video/@seedance_2_5", "name": "EMBER", "orientation": "portrait",
       "scenes": [{"kind": "title", "heading": "EMBER", "text": "", "items": [], "seconds": 2}]}


# ---------------------------------------------------------------- 1. one cut with the ending

def test_three_planned_shots_and_an_existing_ending_make_one_cut_in_that_order(client, monkeypatch):
    me = register(client)
    quick = quick_id(client)
    take = clip(client, me["id"], "take", "green", project=quick)
    ending = clip(client, me["id"], "ending", "white", project=quick, workflow="edit/html",
                  settings=json.dumps({"project": "ember-end", "project_dir": "x"}))
    cut = dict(CUT, uses=[{"item": take, "asset": 0, "slot": "clip"}, {"item": ending, "asset": 0, "slot": "end"}],
               scenes=CUT["scenes"] + [{"kind": "end", "heading": "EMBER", "text": "", "items": [], "seconds": 2}])
    model(monkeypatch, client, {"thought": "", "reply": "Three shots and the cut.", "steps": [*SHOTS, cut]})
    steps = client.post("/api/agent/plan", json={"instruction": "the final cut"}).json()["steps"]
    final = steps[-1]["assemble"]
    assert final["steps"] == [0, 1, 2] and [c["id"] for c in final["clips"]] == [take]      # shots, then the named take
    assert final["end_video"] == ending and final["end"] is None and final["title"]["heading"] == "EMBER"
    assert steps[-1]["routes"] == {"title": "built-in card", "ending": "HyperFrames project"}
    assert steps[-1]["facts"] == "3 shots · 1 take · title card · ending: HyperFrames project"
    # an ending that is not there: left out, with the reason
    model(monkeypatch, client, {"thought": "", "reply": "Cut.", "steps": [*SHOTS, dict(CUT, uses=[{"item": 99999, "asset": 0, "slot": "end"}])]})
    plan = client.post("/api/agent/plan", json={"instruction": "the final cut"}).json()
    assert [s["name"] for s in plan["steps"]] == ["Shot 1", "Shot 2", "Shot 3"]
    assert any("99999" in e.get("text", "") for e in plan["activity"])


def test_the_plan_runner_puts_shots_then_takes_then_the_ending(monkeypatch):
    from scene import approval   # Task 57B's approved takes: none here, each clip stays as it is
    monkeypatch.setattr(approval, "film_takes", lambda db, project_id, ids, user_id=None: (list(ids), [], {}))
    monkeypatch.setattr(approval, "not_approved_words", lambda waiting, notes: "")

    class Runner:
        db = None

        async def _result(self, plan_id, steps, index, waiting):
            return 100 + index

        def _row(self, plan_id, user_id=None):
            return {"user_id": 1}

        def _set_step(self, plan_id, step, only_job=None, **changes):
            pass
    steps = [{"name": "A"}, {"name": "B"}, {"name": "C"}, {"name": "Ending", "page": {}}, {"name": "Cut"}]
    cut = {"name": "Cut", "steps": [0, 1, 2], "clips": [{"id": 7, "start": 0, "end": 0, "name": "take"}], "end_step": 3,
           "title": None, "end": None, "look": "dark", "shape": "portrait"}
    body = asyncio.run(plans.PlanRunner._cut(Runner(), 1, steps, 4, cut, 5))
    assert [c["id"] for c in body["clips"]] == [100, 101, 102, 7] and body["end_video"] == 103
    body = asyncio.run(plans.PlanRunner._cut(Runner(), 1, steps, 4, dict(cut, end_step=None, end_video=55), 5))
    assert body["end_video"] == 55


def test_the_cut_crossfades_into_the_ending_and_keeps_how_it_was_made(client):
    me = register(client)
    shots = [clip(client, me["id"], "s%d" % n, colour) for n, colour in enumerate(("red", "blue", "yellow"))]
    ending = clip(client, me["id"], "end", "white", seconds=2, workflow="edit/html", settings=json.dumps({"project": "p", "project_dir": "d"}))
    gone = client.post("/api/edit/assemble", json={"clips": [{"id": s} for s in shots], "end_video": 99999, "end_name": "The ending"})
    assert gone.status_code == 404 and "The ending" in gone.json()["detail"]                    # named, as a missing take is
    item = made_by(client, client.post("/api/edit/assemble", json={"name": "EMBER", "clips": [{"id": s} for s in shots],
                                                                    "end_video": ending, "end": {"heading": "Unused", "text": ""}}))
    context, settings = item["context"], item["settings"]
    assert abs(context["duration"] - (3 + 2 - media.FADE)) < 0.05                             # the ending crossfaded in
    # ending_at: where the ending is fully in, past the crossfade that starts at 3 - FADE
    assert len(context["parts"]) == 4 and abs(context["ending_at"] - 3.0) < 0.1
    assert context["ending_route"] == "HyperFrames project" and "title_route" not in context
    assert settings["details"] == [["Ending", "HyperFrames project"]] and settings["end"] is None
    # the built-in card, when that is what the cut ends on
    plain = made_by(client, client.post("/api/edit/assemble", json={"clips": [{"id": shots[0]}], "title": {"heading": "Hi", "text": ""},
                                                                     "end": {"heading": "Bye", "text": ""}}))
    assert plain["settings"]["details"] == [["Title", "built-in card"], ["Ending", "built-in card"]]
    assert plain["context"]["ending_route"] == "built-in card" and plain["context"]["ending_at"] > 0


# ---------------------------------------------------------------- 2. the ending made in the same plan

def test_a_page_step_renders_after_its_plate_and_the_cut_ends_on_it(client, monkeypatch):
    me = register(client)
    page_project(client, me["id"], quick_id(client))
    plate = dict(STEP, name="Plate", prompt="The can on copper light, a slow light move.")
    page = {"tool": "page", "name": "Ending", "prompt": "ember-end", "uses": [{"item": -4, "asset": 0, "slot": "plate.mp4"}]}
    cut = dict(CUT, uses=[{"item": -5, "asset": 0, "slot": "end"}])
    model(monkeypatch, client, {"thought": "", "reply": "Shots, the ending, the cut.", "steps": [*SHOTS, plate, page, cut]})
    steps = client.post("/api/agent/plan", json={"instruction": "the ad"}).json()["steps"]
    assert [s["name"] for s in steps] == ["Shot 1", "Shot 2", "Shot 3", "Plate", "Ending", "EMBER"]
    made = steps[4]
    assert made["page"] == {"project": "ember-end", "media": [{"name": "plate.mp4", "step": 3}]}
    assert made["facts"] == "page project ember-end · after step 4" and made["credits"] > 0
    assert plans.waits(made) and not plans.waits({"page": {"project": "x", "media": [{"name": "a.mp4", "item": 3}]}})
    final = steps[5]
    assert final["assemble"]["steps"] == [0, 1, 2]                    # the plate is the ending's, not a shot of the cut
    assert final["assemble"]["end_step"] == 4 and final["routes"]["ending"] == "HyperFrames project"
    # priced as render_html prices the project's film (a motion graphic of its length)
    assert plans.page_price(client.app.state, me["id"], quick_id(client), "ember-end") == made["credits"]
    # a page that is not written, or a step it plays that comes after it: left out with the reason
    model(monkeypatch, client, {"thought": "", "reply": "x", "steps": [*SHOTS, dict(page, prompt="nothing-here", uses=[])]})
    plan = client.post("/api/agent/plan", json={"instruction": "the ad"}).json()
    assert len(plan["steps"]) == 3 and any("nothing-here" in e.get("text", "") for e in plan["activity"])
    model(monkeypatch, client, {"thought": "", "reply": "x", "steps": [dict(page, uses=[{"item": -2, "asset": 0, "slot": "plate.mp4"}]), plate]})
    plan = client.post("/api/agent/plan", json={"instruction": "the ad"}).json()
    assert [s["name"] for s in plan["steps"]] == ["Plate"]
    # a library file of this module may be played; one of another module never (checked when the plan is made)
    mine = clip(client, me["id"], "logo-plate", "blue", project=quick_id(client))
    other_module = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    theirs = clip(client, me["id"], "far-plate", "blue", project=other_module)
    for item, kept in ((mine, True), (theirs, False)):
        model(monkeypatch, client, {"thought": "", "reply": "x", "steps": [dict(page, uses=[{"item": item, "asset": 0, "slot": "plate.mp4"}])]})
        plan = client.post("/api/agent/plan", json={"instruction": "the ad"}).json()
        assert bool(plan["steps"]) == kept and (kept or any(str(item) in e.get("text", "") for e in plan["activity"]))
    # an ending page made by another page step than the one the cut ends on keeps its shot in the cut
    other_page = dict(page, name="Logo sting", uses=[{"item": -1, "asset": 0, "slot": "plate.mp4"}])
    model(monkeypatch, client, {"thought": "", "reply": "x", "steps": [*SHOTS, other_page, dict(CUT, uses=[])]})
    steps = client.post("/api/agent/plan", json={"instruction": "the ad"}).json()["steps"]
    assert steps[-1]["assemble"]["steps"] == [0, 1, 2]


def test_the_runner_queues_a_page_step_with_its_plate_from_the_plan_reservation(monkeypatch):
    """PlanRunner._queue of a page step, with fakes: the plate's result goes into the page's media slot, the film is
    queued through film.queue (render_html's path) in this plan's module while the plan's reservation pays (PREPAID),
    and nothing else is charged."""
    from scene.api import film as film_api
    from scene.credits import PREPAID
    queued = []

    def fake_queue(request, user, body, module=None):
        queued.append((body, module, PREPAID.get()))
        return {"job": "job-page"}

    class Runner:
        state = type("State", (), {"db": None})()

        def _row(self, plan_id):
            return {"project_id": 42}

        async def _result(self, plan_id, steps, index, waiting):
            assert (index, waiting) == (0, 1)   # it waits for the plate, as the cut waits for its shots
            return 900

    monkeypatch.setattr(film_api, "queue", fake_queue)
    steps = [{"name": "Plate", "kind": "video"}, {"name": "Ending", "page": {"project": "ember-end",
                                                                            "media": [{"name": "plate.mp4", "step": 0},
                                                                                      {"name": "logo.png", "item": 77}]}}]
    job = asyncio.run(plans.PlanRunner._queue(Runner(), 7, {"id": 1}, steps, 1))
    body, module, paid_by = queued[0]
    assert job == "job-page" and module == 42 and paid_by == 7
    assert body["op"] == "html" and body["project"] == "ember-end" and body["project_id"] == 42
    assert body["media"] == [{"name": "plate.mp4", "item": 900}, {"name": "logo.png", "item": 77}]
    assert PREPAID.get() is None   # the reservation's mark is put back after


# ---------------------------------------------------------------- 3. the server holds the line

CARD_CUT = {"tool": "assemble", "name": "EMBER", "scenes": [{"kind": "end", "heading": "EMBER", "text": "Cold brew", "items": [], "seconds": 3}]}


def ending_notes(seen):
    return sum(str(m["content"]).count("Design the ending with Motion graphics") for m in seen[-1] if m["role"] == "user")   # the whole talk


def test_an_ad_films_built_in_card_is_sent_back_once(client, monkeypatch):
    register(client)
    calls = [{"tool": "finish", "reply": "The cut.", "steps": [CARD_CUT]}, {"tool": "finish", "reply": "The cut.", "steps": [CARD_CUT]}]
    plan, _, seen = turn(client, monkeypatch, "/ad-film make the final cut", main=calls, run="t59-card")
    assert ending_notes(seen) == 1 and "/ad/motion" in seen[1][-1]["content"]
    assert plan["turn_stats"]["sent_back"].count("plain card") == 1
    assert agent.send_back_kind(agent.ENDING_NOTE.format(path="/ad/motion")) == "Designing the ending, not a plain card"
    # Reel's note names its own motion path
    _, _, seen = turn(client, monkeypatch, "/reel make the final cut", main=calls[:1], run="t59-reel")
    assert ending_notes(seen) == 1 and "/reel/motion" in seen[1][-1]["content"]


def test_a_plain_card_asked_for_is_never_sent_back(client, monkeypatch):
    register(client)
    calls = [{"tool": "finish", "reply": "The cut.", "steps": [CARD_CUT]}]
    _, _, seen = turn(client, monkeypatch, "/ad-film just a plain end card is fine", main=calls, run="t59-plain")
    assert ending_notes(seen) == 0
    history = [{"instruction": "/ad-film make it", "reply": "Should the ending be designed, or is a plain card enough?"}]
    _, _, seen = turn(client, monkeypatch, "/ad-film yes", main=calls, run="t59-yes", history=history)
    assert ending_notes(seen) == 0
    _, _, seen = turn(client, monkeypatch, "/ad-film the cut", run="t59-draft",
                      main=[{"tool": "state_write", "path": "/ad/brief", "value": json.dumps({"product": "EMBER", "level": "Draft"})}, *calls])
    assert ending_notes(seen) == 0
    _, _, seen = turn(client, monkeypatch, "make a black title card saying EMBER and join my clips", main=calls)
    assert ending_notes(seen) == 0                                                           # outside an Ad film or Reel run
    # a cut that ends on a real ending is not sent back for an "end" scene it also holds; a title card still is
    ended = dict(CARD_CUT, uses=[{"item": 5, "asset": 0, "slot": "end"}])
    assert not agent.built_in_card([ended])
    assert agent.built_in_card([dict(ended, scenes=ended["scenes"] + [{"kind": "title", "heading": "x"}])])
    _, _, seen = turn(client, monkeypatch, "/ad-film the cut", main=[{"tool": "finish", "reply": "The cut.", "steps": [ended]}], run="t59-ended")
    assert ending_notes(seen) == 0


def test_the_plain_card_words():
    for said in ("a plain card", "Simple end card please", "just a card", "basic title", "plain ending is ok"):
        assert agent.plain_card_asked(said), said
    for said in ("make the ending pop", "card answers: Instagram", "a plain white bottle", "no plain card please",
                 "I don't want a simple ending", "never a basic end card", "not just a card"):
        assert not agent.plain_card_asked(said), said
    for said in ("a black title card saying EMBER", "white end card with the logo", "make a title card saying Cold brew"):
        assert agent.plain_card_asked(said), said                                            # a card asked for directly
    assert agent.is_draft({"level": "Draft"}) and agent.is_draft({"draft": True}) and agent.is_draft('{"mode": "draft"}')
    assert agent.is_draft({"stage": "draft cut"}) and agent.is_draft({"quality": '"Draft"'})
    assert not agent.is_draft({"level": "Final"}) and not agent.is_draft(None)
    assert not agent.is_draft({"product": "draft beer", "notes": "a draft of the idea"})       # free text never counts
    assert not agent.is_draft("Craft draft beer for the summer") and not agent.is_draft({"mode": "drafty"})


# ---------------------------------------------------------------- 4. the rule text

def test_the_rules_say_the_cards_are_the_plain_house_style():
    rules = " ".join(agent.system().split())
    for said in ('Its "scenes" title and end cards are the plain house style, for a plain card the user asks for or a quick draft.',
                 "An ad's or a brand's ending is made with the Motion graphics skill and ends the cut through \"uses\" slot \"end\"",
                 'A "page" step renders the page project named in "prompt" after the steps in its "uses"'):
        assert said in rules, said
    block = agent.SYSTEM[agent.SYSTEM.index('- "assemble" ends a film'):]
    assert len(block[:block.index("\n- ")].splitlines()) == 5          # the bullet: 5 lines, as before Task 59
    assert agent.PAGE_TOOL in agent.reply_format(["video/x"])["properties"]["steps"]["items"]["properties"]["tool"]["enum"]


# ---------------------------------------------------------------- 5. motion tools in ad work

def offered(client, monkeypatch, instruction, run):
    seen = {}

    async def ask_with_tools(system, message, workflow_ids, tools, finishing=None, **kw):
        seen["tools"] = set(tools)
        return {"reply": "ok", "steps": [], "thought": "", "direction": "", "question": None, "tools": [], "tokens": {}}
    with monkeypatch.context() as patched:   # put back after: a turn() after it talks through chat
        patched.setattr(client.app.state.agent, "ask_with_tools", ask_with_tools)
        assert client.post("/api/agent/plan", json={"instruction": instruction, "run": run}).status_code == 200
    return seen["tools"]


def test_brand_is_offered_in_an_ad_film_run_and_the_rest_from_stage_10(client, monkeypatch):
    register(client)
    client.app.state.db.set_setting("agent_tool_search", "off")
    early = offered(client, monkeypatch, "/ad-film an ad for EMBER cold brew", "t59-tools")
    assert "brand" in early and "motion_template" not in early and "motion_batch" not in early   # a run before stage 10
    turn(client, monkeypatch, "/ad-film go on", run="t59-tools",
         main=[{"tool": "state_write", "path": "/ad/stage", "value": "10 Cut and sound"}, {"tool": "finish", "reply": "Cutting."}])
    late = offered(client, monkeypatch, "/ad-film go on", "t59-tools")
    assert {"brand", "motion_template", "motion_batch", "site_capture"} <= late
    other = offered(client, monkeypatch, "make a picture of a red car", "t59-other")
    assert "brand" not in other                                                             # outside: as before
    reel = offered(client, monkeypatch, "/reel a reel for EMBER cold brew", "t59-reel-tools")
    assert "brand" in reel                                                                  # Reel's Needs step uses it too
    client.app.state.db.set_setting("agent_tool_search", "default")                       # tool search on: nothing taken away
    on = offered(client, monkeypatch, "make a picture of a red car", "t59-on")
    assert {"brand", "motion_template", "motion_batch", "site_capture"} <= on


# ---------------------------------------------------------------- 6. the route, read back

def test_how_a_cut_was_made_is_read_from_its_ending():
    assert agent.ending_route("edit/motion", {}) == "motion step"
    assert agent.ending_route("edit/html", {"batch": "b", "project_dir": "x", "variables": {}}) == "template"
    assert agent.ending_route("edit/html", {"project": "p", "project_dir": "x"}) == "HyperFrames project"
    assert agent.ending_route("edit/html", {"html": "<div>"}) == "html page"
    steps = [{"tool": "generate"}, {"tool": "page"}, {"tool": "assemble", "uses": [{"item": -2, "slot": "end"}]},
             {"tool": "assemble", "scenes": [{"kind": "title"}, {"kind": "end"}]},
             {"tool": "assemble", "uses": [{"item": 9, "slot": "end"}]}]
    assert agent.cut_routes(steps, {9: ("edit/motion", {})}) == [
        {"name": "Final cut", "title": "", "ending": "HyperFrames project"},
        {"name": "Final cut", "title": "built-in card", "ending": "built-in card"},
        {"name": "Final cut", "title": "", "ending": "motion step"}]
    # -N is the model's own numbering: a step it gave that is not an object still counts
    assert agent.cut_routes(["junk", {"tool": "page"}, {"tool": "assemble", "uses": [{"item": -2, "slot": "end"}]}])[0]["ending"] == "HyperFrames project"


def test_the_console_run_shows_each_cuts_route(client, monkeypatch):
    from test_api import console
    me = register(client)
    state = client.app.state
    state.traces.record("plan", "opus", "opus", 1.0, [{"role": "user", "content": "x"}], {}, content={"steps": [CARD_CUT]})
    call = state.db.one("SELECT id, run FROM agent_calls ORDER BY id DESC LIMIT 1")
    found = console(client).get("/api/admin/agent/runs/call-{}".format(call["id"])).json()
    assert found["calls"][0]["cut_routes"] == [{"name": "EMBER", "title": "", "ending": "built-in card"}]
    # an ending whose row can't be read never takes the run view down
    bad = state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
                       "VALUES (?, 'edit/html', 'video', 'bad', 'bad.mp4', '{}', '{}', 1)", (me["id"],))
    state.traces.record("plan", "opus", "opus", 1.0, [{"role": "user", "content": "x"}], {},
                        content={"steps": [dict(CARD_CUT, uses=[{"item": bad, "asset": 0, "slot": "end"}])]})
    call = state.db.one("SELECT id FROM agent_calls ORDER BY id DESC LIMIT 1")
    import types
    from scene.api import admin as admin_api

    def loads(text, *a, **k):   # the row's settings read back as text that is not JSON
        if text == "{}":
            raise ValueError("not JSON")
        return json.loads(text, *a, **k)
    monkeypatch.setattr(admin_api, "json", types.SimpleNamespace(**{n: getattr(json, n) for n in ("dumps", "dump", "load")}, loads=loads))
    answer = console(client).get("/api/admin/agent/runs/call-{}".format(call["id"]))
    assert answer.status_code == 200 and answer.json()["calls"][0]["cut_routes"][0]["ending"] == "built-in card"


# ---------------------------------------------------------------- 7. the last look includes the ending

def test_a_cuts_frames_hold_three_of_its_ending(tmp_path):
    wanted, start = sight.cut_moments(18, 15.25)
    assert len(wanted) == sight.VIDEO_FRAMES and start == 15.25
    assert wanted[-3:] == [15.45, 16.62, 17.7] and all(t < 15.25 for t in wanted[:-3])
    old, start = sight.cut_moments(10, None)                                              # a cut made before: its last 3 s
    assert start == 7.0 and old[-1] == 9.7 and len(old) == sight.VIDEO_FRAMES
    # few pictures left: the ending's frames come first, then the film before it
    assert sight.cut_moments(18, 15.25, count=2)[0] == [15.45, 16.62]
    assert sight.cut_moments(18, 15.25, count=3)[0] == [15.45, 16.62, 17.7]
    assert sight.cut_moments(18, 15.25, count=4)[0] == [7.62, 15.45, 16.62, 17.7]
    film = tmp_path / "cut.mp4"
    asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=64x64:r=24:d=6", "-pix_fmt", "yuv420p", film))
    seen = asyncio.run(sight.of_video(film, "item 1 “Cut”", ending_at=4.0))
    assert len(seen) == sight.VIDEO_FRAMES and [p["note"].endswith(", ending") for p in seen] == [False] * 5 + [True] * 3
    plain = asyncio.run(sight.of_video(film, "item 1 “Cut”"))
    assert not any("ending" in p["note"] for p in plain)
    assert "shows the product, reads at phone size, and matches the film's look" in agent.CUT_LOOK


# ---------------------------------------------------------------- 8. the agent's own ffmpeg cut keeps its ending too

def ffmpeg_cut(client, inputs, board="Final video", name="EMBER ad"):
    """An ffmpeg cut (the agent's own command) of these videos joined in order: its library item."""
    argv = [part for n in range(len(inputs)) for part in ("-i", "v{}.mp4".format(n))]
    argv += ["-filter_complex", "".join("[{}:v]".format(n) for n in range(len(inputs))) + "concat=n={}:v=1:a=0[v]".format(len(inputs)),
             "-map", "[v]", "-pix_fmt", "yuv420p", "cut.mp4"]
    body = {"op": "ffmpeg", "name": name, "argv": argv, "outputs": [{"name": "cut.mp4"}], "reason": "the final cut",
            "inputs": [{"name": "v{}.mp4".format(n), "item": i} for n, i in enumerate(inputs)], "project_id": quick_id(client), **({"board": board} if board else {})}
    return made_by(client, client.post("/api/edit/film", json=body))


def test_an_ffmpeg_cut_on_final_video_that_ends_on_a_designed_ending_keeps_it(client):
    me = register(client)
    quick = quick_id(client)
    shots = [clip(client, me["id"], "f%d" % n, colour, seconds=2, project=quick) for n, colour in enumerate(("red", "blue"))]
    ending = clip(client, me["id"], "fend", "white", seconds=1, project=quick, workflow="edit/html",
                  settings=json.dumps({"project": "ember-end", "project_dir": "d"}))
    item = ffmpeg_cut(client, [*shots, ending])
    context, settings = item["context"], item["settings"]
    assert settings["end_video"]["id"] == ending and settings["end_video"]["route"] == "HyperFrames project"
    assert settings["details"] == [["Ending", "HyperFrames project"]]
    assert context["ending_route"] == "HyperFrames project"
    assert abs(context["ending_at"] - (context["duration"] - 1.0)) < 0.1 and abs(context["ending_at"] - 4.0) < 0.1
    # an html page ending reads as one
    page = clip(client, me["id"], "fpage", "yellow", seconds=1, project=quick, workflow="edit/html", settings=json.dumps({"html": "<div>"}))
    assert ffmpeg_cut(client, [shots[0], page])["settings"]["details"] == [["Ending", "html page"]]
    # not on Final video, or ending on a plain shot: nothing is kept
    for made in (ffmpeg_cut(client, [*shots, ending], board=None), ffmpeg_cut(client, [ending, shots[0]])):
        assert "end_video" not in made["settings"] and "details" not in made["settings"]
        assert "ending_at" not in made["context"] and "ending_route" not in made["context"]


def test_the_ffmpeg_ending_is_its_last_video_input():
    rows = {1: {"id": 1, "kind": "video", "workflow": "video/x", "settings": "{}", "name": "Shot"},
            2: {"id": 2, "kind": "video", "workflow": "edit/motion", "settings": "{}", "name": "End"},
            3: {"id": 3, "kind": "audio", "workflow": "audio/x", "settings": "{}", "name": "Music"},
            4: {"id": 4, "kind": "image", "workflow": "edit/html", "settings": "{}", "name": "Still"}}
    inputs = lambda *ids: [{"name": "a{}.mp4".format(i), "item": i} for i in ids]
    assert agent.ffmpeg_ending(inputs(1, 2, 3, 4), rows) == {"id": 2, "name": "End", "route": "motion step"}   # music and a still skipped
    assert agent.ffmpeg_ending(inputs(2, 1, 3), rows) is None                                                 # ends on a plain shot
    assert agent.ffmpeg_ending(inputs(3), rows) is None and agent.ffmpeg_ending("junk", rows) is None


def test_the_last_look_at_an_ffmpeg_cut_holds_three_of_its_ending(client, monkeypatch):
    from test_agent_shots import hosted
    from test_motion_sight import empty_book, results
    me = register(client)
    quick = quick_id(client)
    shots = [clip(client, me["id"], "g%d" % n, colour, seconds=2, project=quick) for n, colour in enumerate(("red", "blue"))]
    ending = clip(client, me["id"], "gend", "white", seconds=2, project=quick, workflow="edit/html",
                  settings=json.dumps({"project": "ember-end", "project_dir": "d"}))
    cut = ffmpeg_cut(client, [*shots, ending])["id"]
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client, {"tool": "look", "op": "see", "item": cut}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "look at the cut", "project_id": quick})
    told = results(seen, "look")[0]
    assert len(told["pictures"]) == sight.VIDEO_FRAMES
    assert [p.endswith(", ending") for p in told["pictures"]] == [False] * 5 + [True] * 3
