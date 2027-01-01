"""Task 60 (57-motion-plan-and-levels.md), Part 1: one motion plan, as fields.

1. The craft skill motion-director: hidden, stage plan, under 4 KB, loaded by Ad film, Reel, Motion graphics and Script
   to Video; /ad/motion and /reel/motion only point to the spec.
2. /motion/spec/<piece> saved and read back (one object, or its fields as leaves).
3. A video render is compared with its piece by code: length, shape, every line of words, the route; each difference
   told once, one line each, in the render's tool result.

The model is always faked: no paid call is made."""

import json

import pytest

from scene import core, motion_spec, pages, skills
from scene.api import workspace
from test_api import register
from test_agent_shots import hosted
from test_motion_sight import clip_file, empty_book, item, results

pytestmark = pytest.mark.usefixtures("in_quick")

SPEC = {"purpose": "ending", "seconds": 3, "shape": "9:16", "level": "Standard", "motif": "copper light",
        "words": [{"at": 1.0, "text": "EMBER"}, {"at": 2.0, "text": "Warmth, poured slow."}],
        "route": "HyperFrames project", "moments": [{"at": 1.2, "see": "the full mark"}]}


# ---------------------------------------------------------------- 1. the skill

def test_motion_director_is_a_small_hidden_plan_skill_the_four_headers_load():
    found = skills.load()
    every = {s["id"]: s for s in found}
    md = every["motion-director"]
    assert md["craft"] and skills.hidden(md) and md["stage"] == "plan"
    assert len(md["text"].encode("utf-8")) < 4096 and "/motion/spec/<piece>" in md["text"]
    for field in motion_spec.FIELDS:
        assert "`{}`".format(field) in md["text"], field
    for header in ("ad-film", "reel", "motion-graphics", "story-to-screen"):
        assert "motion-director" in every[header]["uses"], header
        assert "motion-director" in every[header]["text"], header
    ad = every["ad-film"]["text"]
    assert "`/ad/motion` only points to it" in ad and "`motif`, `brand_in`" not in ad   # one place, not two
    assert "points to the spec" in every["reel"]["text"]


# ---------------------------------------------------------------- 2. saved and read back

def test_the_spec_is_saved_and_read_back_as_one_object_or_as_leaves(client):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    memory = core.Core(client.app.state.db, me["id"], "", project)
    memory.write("/motion/spec/ember-ending", SPEC)
    memory.write("/motion/spec/ember-title/purpose", "title")
    memory.write("/motion/spec/ember-title/seconds", "2 s")
    memory.write("/motion/spec/ember-title/shape", "9:16")
    spec = motion_spec.pieces(memory.read(motion_spec.PATH, 0, motion_spec.LEAVES))
    assert spec["ember-ending"] == SPEC
    assert spec["ember-title"] == {"purpose": "title", "seconds": "2 s", "shape": "9:16"}
    assert motion_spec.pieces(memory.read("/motion/spec/ember-ending")) == {"": SPEC}   # one piece read alone
    assert motion_spec.pieces({"missing": True}) == {}


# ---------------------------------------------------------------- 3. the comparison, by code

RENDER = {"seconds": 3.0, "width": 1080, "height": 1920, "route": "HyperFrames project",
          "text": '<div class="mark"><span>E</span><span>M</span>BER</div><script>tl.set(".tag", {text: "Warmth, poured slow."})</script>'}


def test_a_render_that_matches_its_plan_says_nothing():
    assert motion_spec.differences(SPEC, RENDER) == []
    assert motion_spec.differences(SPEC, dict(RENDER, text="<h1>ember</h1><p>WARMTH &mdash; poured slow</p>")) == []


def test_each_difference_is_one_line():
    found = motion_spec.differences(SPEC, {"seconds": 5.0, "width": 1920, "height": 1080, "route": "html page",
                                           "text": "<h1>EMBER</h1><p>Warmth, pored slow.</p>"})
    assert found == ["Length: planned 3 s, rendered 5 s.",
                     "Shape: planned 9:16, rendered 1920x1080.",
                     "Words: “Warmth, poured slow.” is not on the page as planned (missing, or spelt differently).",
                     "Route: planned HyperFrames project, made as an html page."]
    assert all("\n" not in line for line in found)
    # a library item or a template is rendered as a project too; a field left open is not checked
    assert motion_spec.differences(dict(SPEC, route="library item"), RENDER) == []
    assert motion_spec.differences({"purpose": "title", "seconds": "about 3 seconds", "shape": "portrait"}, RENDER) == []
    assert motion_spec.differences(dict(SPEC, route="built-in card"), RENDER) == [
        "Route: planned built-in card, made as a HyperFrames project."]


def test_the_piece_is_the_one_named_as_the_project_else_the_only_one():
    spec = {"ember-ending": SPEC, "ember-title": {"purpose": "title", "seconds": 2, "shape": "9:16", "route": "html page"}}
    assert motion_spec.piece_for(spec, "ember-ending", "HyperFrames project")[0] == "ember-ending"
    assert motion_spec.piece_for(spec, "", "html page")[0] == "ember-title"        # the only one planned as a page
    assert motion_spec.piece_for(spec, "other", "HyperFrames project") == (None, None)
    assert motion_spec.piece_for({"x": SPEC}, "other", "HyperFrames project") == (None, None)   # another project: not it
    assert motion_spec.piece_for({"x": SPEC}, "", "html page")[0] == "x"                           # a page: the only piece
    assert motion_spec.piece_for({"": SPEC}, "other", "HyperFrames project")[0] == ""


def test_a_difference_is_told_once():
    spec = {"ember-ending": dict(SPEC, level="")}   # no level: no fix-round count said
    missing = dict(RENDER, text="<h1>EMBER</h1>")
    note, told = motion_spec.report(spec, "ember-ending", missing, None)
    assert note.startswith("Studio compared this render with its plan (/motion/spec/ember-ending):")
    assert note.count("\n- ") == 1 and "Warmth, poured slow." in note
    again, told = motion_spec.report(spec, "ember-ending", missing, told)
    assert again == "" and told["ember-ending"]["renders"] == 2
    longer, _ = motion_spec.report(spec, "ember-ending", dict(missing, seconds=6), told)   # only what is new
    assert longer.count("\n- ") == 1 and "Length: planned 3 s, rendered 6 s." in longer


def fake_render(client, monkeypatch, me, project, filename, width=1080, height=1920, seconds=3):
    """film.queue makes one video (with its size and length in its context); the job is done at once."""
    from scene.api import film
    renders = []

    def queue(request, user, body, module=None):
        renders.append(1)
        job = "job-{}".format(len(renders))
        client.app.state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
                                "VALUES (?, ?, 'Motion page', 'edit/html', 'video', '{}', 'done', 1)", (job, me["id"]))
        made = item(client, me["id"], project, "video", "Motion page", filename, job=job)
        client.app.state.db.run("UPDATE generations SET context = ? WHERE id = ?",
                                (json.dumps({"duration": seconds, "width": width, "height": height}), made))
        return {"job": job, "name": "Motion page"}

    async def finished(state, job):
        return {"status": "done"}
    monkeypatch.setattr(film, "queue", queue)
    monkeypatch.setattr(workspace, "_finished", finished)


def test_a_render_missing_a_line_of_words_is_reported_once_in_its_result(client, monkeypatch):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    core.Core(client.app.state.db, me["id"], "", project).write("/motion/spec/ember-ending", SPEC)
    base = pages.root(client.app.state.assets_dir.parent, me["id"], project)
    pages.write(base, "ember-ending/index.html", '<div data-composition-id="root"><h1>EMBER</h1></div>')
    pages.write(base, "ember-ending/spec.md", "Words: EMBER, then Warmth, poured slow.")   # spec.md is not the page
    folder = client.app.state.outputs.folder(me["id"])
    fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name)
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client,
                  {"tool": "render_html", "project": "ember-ending", "frames": [1.2]},   # Task 62: stills of its moments before the video
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    plan = client.post("/api/agent/plan", json={"instruction": "render the ending", "project_id": project, "run": "tab1"}).json()
    still, first, second = [m["content"] for m in results(seen, "render_html")]
    assert "Studio compared this render with its plan (/motion/spec/ember-ending):" in first
    assert "- Words: “Warmth, poured slow.” is not on the page as planned" in first and "EMBER”" not in first
    assert "compared this render" not in second and "compared this render" not in still   # once; stills not compared
    said = [e["text"] for e in plan["activity"] if e["type"] == "activity"]
    assert "Compared the render with its motion plan: 1 to fix" in said


def test_no_spec_no_comparison(client, monkeypatch):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Plain"}).json()["id"]
    folder = client.app.state.outputs.folder(me["id"])
    fake_render(client, monkeypatch, me, project, clip_file(folder, "p.mp4", 1).name)
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client, {"tool": "render_html", "html": "<h1>Hi</h1>", "width": 1080, "height": 1920, "duration": 3},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render it", "project_id": project, "run": "tab1"})
    assert "compared this render" not in results(seen, "render_html")[0]["content"]


# ---------------------------------------------------------------- Part 2: what each level means for motion (pure)

def test_each_level_fills_its_motion_settings_and_keeps_what_the_user_set():
    draft, standard, final = (motion_spec.settings(level) for level in ("draft", "standard", "final"))
    assert (draft["card"], standard["card"], final["card"]) == (True, False, False)
    assert "built-in card" in draft["routes"] and "built-in card" not in standard["routes"] + final["routes"]
    assert "library item" in standard["routes"] and "library item" not in final["routes"]
    assert (draft["fix_rounds"], standard["fix_rounds"], final["fix_rounds"]) == (0, 1, 2)
    assert (draft["stills"], standard["stills"]) == ("the lockup only", "the spec's moments")
    assert (draft["concepts"], standard["concepts"], final["concepts"]) == (False, False, True)
    assert motion_spec.settings("final", {"fix_rounds": 0, "nonsense": 1})["fix_rounds"] == 0   # the user's word kept
    assert motion_spec.settings("bogus") == standard                                           # Standard by default
    assert motion_spec.level_of("Final", "draft") == "final" and motion_spec.level_of("", "draft") == "draft"


def test_the_level_is_filled_into_a_spec_only_where_it_is_open():
    assert motion_spec.filled({"purpose": "ending"}, "final")["level"] == "Final"
    assert motion_spec.filled({"purpose": "ending"}, None)["level"] == "Standard"
    assert motion_spec.filled({"purpose": "ending", "level": "Draft"}, "final")["level"] == "Draft"   # never over it
    assert motion_spec.filled("not an object", "final") == "not an object"


def test_the_motion_review_and_the_fix_rounds_follow_the_level():
    assert [motion_spec.review_on("draft", s) for s in ("on", "off")] == [False, False]
    assert [motion_spec.review_on("standard", s) for s in ("on", "off")] == [True, False]
    assert [motion_spec.review_on("final", s) for s in ("on", "off")] == [True, True]
    assert motion_spec.rounds_note("draft", 1).startswith("Draft: no fix round")
    assert motion_spec.rounds_note("standard", 1) == "" and "one fix round" in motion_spec.rounds_note("standard", 2)
    assert motion_spec.rounds_note("final", 2) == "" and "two fix rounds" in motion_spec.rounds_note("final", 3)
    assert motion_spec.rounds_note("final", 4) != ""   # past them too: report says it once a level
    spec = {"end": dict(SPEC, level="Draft")}
    note, told = motion_spec.report(spec, "end", RENDER, None)
    assert note.startswith("Draft: no fix round") and told["end"]["renders"] == 1


# ---------------------------------------------------------------- Part 2: the level in the studio (51B's choice)

@pytest.mark.parametrize("said,switch,reviewed", [
    ("render the ending, a rough draft", "on", False),            # Draft: never
    ("render the ending", "on", True), ("render the ending", "off", False),   # Standard: the switch
    ("render the ending, this is the final version", "off", True),   # Final: always
])
def test_the_motion_review_follows_the_level(client, monkeypatch, said, switch, reviewed):
    from test_motion_sight import fake_render as render_made, picture_file
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    folder = client.app.state.outputs.folder(me["id"])
    render_made(client, monkeypatch, me, project, [("video", "Motion page", clip_file(folder, "v.mp4", 1).name),
                                                   ("image", "Review sheet · beats", picture_file(folder, "r.jpg").name)])
    empty_book(monkeypatch)
    client.app.state.db.set_setting("creative_auto_review", switch)
    asked = []

    async def second_opinion(*a, **k):
        asked.append(k)
        return {"critique": "P1 · t=1s · fine", "model": "claude/opus", "tokens": {}}
    monkeypatch.setattr(client.app.state.agent, "second_opinion", second_opinion)
    hosted(monkeypatch, client, {"tool": "render_html", "project": "launch"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": said, "project_id": project})
    assert bool(asked) == reviewed


@pytest.mark.parametrize("said,level", [("plan the ending", "Standard"), ("plan the ending, a rough draft", "Draft")])
def test_a_spec_piece_gets_its_level_where_open_and_hears_what_it_means(client, monkeypatch, said, level):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    empty_book(monkeypatch)
    open_piece = {"purpose": "ending", "seconds": 3, "shape": "9:16"}
    seen = hosted(monkeypatch, client,
                  {"tool": "state_write", "path": "/motion/spec/ember-ending", "value": json.dumps(open_piece)},
                  {"tool": "state_write", "path": "/motion/spec/ember-title", "value": json.dumps(dict(open_piece, level="Final"))},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": said, "project_id": project, "run": "tab1"})
    first, second = [m["content"] for m in results(seen, "state_write")]
    assert "Written: /motion/spec/ember-ending Motion at {}:".format(level) in first
    assert "Motion at Final:" in second and "Want a second ending to choose from?" in second
    spec = motion_spec.pieces(core.Core(client.app.state.db, me["id"], "", project).read(motion_spec.PATH))
    assert spec["ember-ending"]["level"] == level and spec["ember-title"]["level"] == "Final"   # never over it


def test_draft_allows_the_built_in_card_and_standard_sends_it_back(client, monkeypatch):
    from test_skills_37b import turn
    from test_task59 import CARD_CUT, ending_notes
    register(client)
    calls = [{"tool": "finish", "reply": "The cut.", "steps": [CARD_CUT]}, {"tool": "finish", "reply": "The cut.", "steps": [CARD_CUT]}]
    _, _, seen = turn(client, monkeypatch, "/ad-film the cut, a rough draft", main=calls, run="t60-draft")
    assert ending_notes(seen) == 0
    _, _, seen = turn(client, monkeypatch, "/ad-film the cut", main=calls, run="t60-standard")
    assert ending_notes(seen) == 1


def test_review_fixes_a_designed_page_built_as_a_project_and_the_message_level_wins():
    assert motion_spec.differences(dict(SPEC, route="a designed page"), RENDER) == []
    assert motion_spec.route_of("no card, a designed page") == "html page"
    spec = {"end": dict(SPEC, level="Standard")}          # filled by the studio before
    _, told = motion_spec.report(spec, "end", RENDER, None, "final", "final")
    note, _ = motion_spec.report(spec, "end", RENDER, told, "final", "final")
    assert note == ""                                      # Final: the 2nd render is its first fix round, nothing said
    note, told = motion_spec.report(spec, "end", RENDER, told, "standard")
    assert note == ""                                      # Standard now: its rounds count from this render
    note, _ = motion_spec.report(spec, "end", RENDER, told, "standard")
    assert "one fix round" in note                         # Standard (the piece's level) when the message says none
    note, _ = motion_spec.report({"end": dict(SPEC, level="Draft")}, "end", dict(RENDER, seconds=9), None)
    assert "Tell the user what differs from the plan." in note and "Fix the render" not in note



# ---------------------------------------------------------------- Master 2's review

def test_a_studio_filled_level_never_beats_the_runs_level_and_other_words_are_kept():
    piece = motion_spec.filled({"purpose": "ending"}, "draft")
    assert piece["level"] == "Draft" and piece["level_by"] == "studio"
    assert motion_spec.piece_level(piece, "final") == "final"            # the brief went to Final: the run's level wins
    assert motion_spec.piece_level(piece, None) == "draft"               # nothing else says one: the filled one
    assert motion_spec.piece_level({"level": "Draft"}, "final") == "draft"   # the user's own level wins over the run's
    for said, level in (("high quality", "final"), ("premium", "final"), ("a rough one", "draft")):
        kept = motion_spec.filled({"purpose": "ending", "level": said}, "standard")
        assert kept["level"] == said and "level_by" not in kept and motion_spec.piece_level(kept, "standard") == level
    note, _ = motion_spec.report({"end": piece}, "end", RENDER, None, "final")
    assert "Draft" not in note                                           # no "Draft: no fix round" at a Final run


def test_fix_rounds_are_said_once_a_level_counted_from_the_level_change():
    spec = {"end": dict(SPEC, level="")}
    _, told = motion_spec.report(spec, "end", RENDER, None, "final")
    _, told = motion_spec.report(spec, "end", RENDER, told, "final")
    note, told = motion_spec.report(spec, "end", RENDER, told, "standard")   # now Standard: its first render
    assert note == ""
    note, told = motion_spec.report(spec, "end", RENDER, told, "standard")
    assert "Standard: the one fix round" in note
    assert motion_spec.report(spec, "end", RENDER, told, "standard")[0] == ""   # said once
    note, told = motion_spec.report(spec, "end", RENDER, told, "final")       # back to Final: counts again from here
    assert note == ""


def test_the_note_is_capped_framed_and_never_re_tells():
    words = [{"at": n, "text": "Line number {}".format(n)} for n in range(30)]
    spec = {"end": dict(SPEC, level="", words=words)}
    note, told = motion_spec.report(spec, "end", dict(RENDER, text=""), None, frame=lambda text, source: "<ext>\n" + text + "\n</ext>")
    assert note.count("\n- Words:") == motion_spec.NOTE_LINES and "- and 22 more" in note and "<ext>\n- Words" in note
    assert len(note) <= motion_spec.NOTE_CHARS
    seen = set()
    for _ in range(5):   # every line told once, eight a render, none again
        for line in note.splitlines():
            if line.startswith("- Words:") or line.startswith("<ext>- Words:"):
                assert line not in seen
                seen.add(line)
        note, told = motion_spec.report(spec, "end", dict(RENDER, text=""), told)
    assert len(seen) == 30 and note == ""
    small, _ = motion_spec.report(spec, "end", dict(RENDER, text=""), None, room=300)
    assert len(small) <= 300


def test_a_projects_text_is_read_with_caps(tmp_path, monkeypatch):
    (tmp_path / "a.html").write_text("<h1>EMBER</h1>" + "x" * 50, encoding="utf-8")
    (tmp_path / "b.js").write_text("y" * 100, encoding="utf-8")
    (tmp_path / "spec.md").write_text("Warmth", encoding="utf-8")
    monkeypatch.setattr(motion_spec, "FILE_BYTES", 30)
    monkeypatch.setattr(motion_spec, "TOTAL_BYTES", 50)
    text = motion_spec.project_text(tmp_path)
    assert text.startswith("<h1>EMBER</h1>") and "Warmth" not in text and len(text.replace("\n", "")) == 50


def test_review_caps():
    marks = {}
    for _ in range(3):
        assert motion_spec.review_allowed(marks, "film")
        marks = motion_spec.review_counted(marks, "film")
    assert not motion_spec.review_allowed(marks, "film") and not motion_spec.review_allowed(marks, "other")
    failed = motion_spec.review_counted({}, "film", failed=True)
    assert not motion_spec.review_allowed(failed, "film") and motion_spec.review_allowed(failed, "other")


def _final_review_turn(client, monkeypatch, outcomes, renders, runs_=("tab1",), count=None):
    """Final messages (one per run id in runs_, None for no run) that each render the project `renders` times;
    second_opinion answers each of `outcomes` in turn (an exception or a critique). count: the film's review count file
    as it is before (text). Returns (the calls made, the last plan)."""
    from test_motion_sight import fake_render as render_made, picture_file
    from scene import agent as agent_module
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    film = pages.root(client.app.state.assets_dir.parent, me["id"], project) / "launch"
    film.mkdir(parents=True)
    (film / "index.html").write_text("<h1>Launch</h1>", encoding="utf-8")
    if count is not None:
        (film / motion_spec.COUNT_FILE).write_text(count, encoding="utf-8")
    folder = client.app.state.outputs.folder(me["id"])
    render_made(client, monkeypatch, me, project, [("video", "Motion page", clip_file(folder, "v.mp4", 1).name),
                                                   ("image", "Review sheet · beats", picture_file(folder, "r.jpg").name)])
    empty_book(monkeypatch)
    client.app.state.db.set_setting("creative_auto_review", "off")
    asked, left = [], list(outcomes)

    async def second_opinion(*a, **k):
        asked.append(k)
        out = left.pop(0) if left else "P1 · t=1s · fine"
        if isinstance(out, Exception):
            raise agent_module.AgentError(str(out))
        return {"critique": out, "model": "claude/opus", "tokens": {"prompt": 900, "answer": 60}}
    monkeypatch.setattr(client.app.state.agent, "second_opinion", second_opinion)
    plan = None
    for run_id in runs_:
        hosted(monkeypatch, client, *([{"tool": "render_html", "project": "launch"}] * renders), {"tool": "finish", "reply": "Done.", "steps": []})
        plan = client.post("/api/agent/plan", json=dict({"instruction": "render it, this is the final version", "project_id": project},
                                                        **({"run": run_id} if run_id else {}))).json()
    return asked, plan


def test_a_films_reviews_are_capped_whatever_the_run_id(client, monkeypatch):
    asked, _ = _final_review_turn(client, monkeypatch, [], renders=2, runs_=("a", "b", None, "c"))
    assert len(asked) == 3


def test_an_unreadable_count_file_is_the_cap_not_a_reset(client, monkeypatch):
    asked, _ = _final_review_turn(client, monkeypatch, [], renders=2, count="not json")
    assert asked == []


def test_one_retry_means_two_tries_even_near_the_cap(client, monkeypatch):
    asked, _ = _final_review_turn(client, monkeypatch, [RuntimeError("down")], renders=1, count='{"count": 1}')
    assert len(asked) == 2   # the try failed at count 1, the retry ran (count 3 now)
    marks = motion_spec.review_counted({"count": 2}, "launch")   # a first failure never marks the film failed
    assert "failed" not in marks and motion_spec.review_counted({"count": 2}, "launch", failed=True)["failed"] == ["launch"]


def test_final_reviews_each_render_up_to_three_a_run(client, monkeypatch):
    asked, _ = _final_review_turn(client, monkeypatch, [], renders=5)
    assert len(asked) == 3


def test_a_failed_review_is_retried_once_then_the_film_gets_no_more(client, monkeypatch):
    asked, plan = _final_review_turn(client, monkeypatch, [RuntimeError("down"), RuntimeError("down")], renders=3)
    assert len(asked) == 2   # the try and its retry, at the first render; none at the next two
    said = [e.get("text") for e in plan["activity"]]
    assert any(str(t).startswith("No second opinion on the film this time") for t in said)


def test_fix_rounds_count_from_the_level_change():
    spec = {"end": dict(SPEC, level="")}
    told = None
    for _ in range(3):
        _, told = motion_spec.report(spec, "end", RENDER, told, "draft")
    note, told = motion_spec.report(spec, "end", RENDER, told, "final")   # the first render at Final
    assert note == ""
    note, told = motion_spec.report(spec, "end", RENDER, told, "final")
    assert note == ""
    note, told = motion_spec.report(spec, "end", RENDER, told, "final")   # its two fix rounds now used
    assert "Final: the two fix rounds" in note


def test_a_rewrite_keeping_the_studios_level_keeps_its_mark():
    before = {"purpose": "ending", "level": "Standard", "level_by": "studio"}
    assert motion_spec.filled({"purpose": "ending", "level": "Standard"}, "final", before)["level_by"] == "studio"
    assert "level_by" not in motion_spec.filled({"purpose": "ending", "level": "Final"}, "final", before)   # changed: the user's


def test_the_frame_is_never_cut():
    words = [{"at": n, "text": "A long line of words number {}".format(n) * 3} for n in range(8)]
    spec = {"end": dict(SPEC, level="", words=words)}
    frame = lambda text, source: "<ext>\n" + text + "\n</ext>"
    note, _ = motion_spec.report(spec, "end", dict(RENDER, text=""), None, frame=frame, room=500)
    assert "</ext>" in note and note.index("</ext>") > note.index("<ext>")
