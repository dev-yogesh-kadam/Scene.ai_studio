"""Task 62 (59-motion-review-and-tests.md): motion work is checked before it is shown.

Part 1: checks by code on every motion render (motion_check): each check on a small case made to fail it, the pure
rules, and the probe in HyperFrames' own Chrome on a small page (skipped when that Chrome is not on the machine).
Part 2: the gate (motion_gate, wired in workspace): stills before the first video at Standard and Final, a P0 render
held once at the cut, Draft never held, the round and time limit stops.

No model is called: the agent's turns are played (hosted)."""

import asyncio
import json
from pathlib import Path

import pytest

from scene import core, media, motion, motion_check, motion_gate, motion_spec, pages
from scene.api import workspace
from test_api import register
from test_agent_shots import hosted
from test_motion_sight import clip_file, empty_book, item, results

pytestmark = pytest.mark.usefixtures("in_quick")

W, H = 1080, 1920
MOMENTS = [0, 0.4, 0.9, 1.5, 2.1, 2.85]
SPEC = {"purpose": "ending", "seconds": 3, "shape": "9:16", "level": "Standard", "words": [{"at": 1.0, "text": "EMBER"}],
        "route": "HyperFrames project", "moments": [0, 0.4, 0.9, 1.5, 2.1, 2.85]}


def line(text="EMBER", x=200, y=800, w=600, h=140, size=120, opacity=1, contrast=None):
    out = {"text": text, "x": x, "y": y, "w": w, "h": h, "size": size, "opacity": opacity}
    if contrast is not None:
        out["contrast"] = contrast
    return out


def at(t, *lines):
    return {"at": t, "lines": list(lines)}


# ---------------------------------------------------------------- Part 1: each check made to fail (pure rules)

def test_a_line_leaving_the_frame_is_cut_off_and_must_be_fixed():
    out = motion_check.geometry([at(1.5, line(x=700, w=500)), at(2.85, line(x=700, w=500))], W, H)
    assert [(f["p"], f["check"], f["at"]) for f in out] == [(0, "cut off", 2.85)]
    assert "leaves the frame at the right" in out[0]["line"]


def test_a_line_coming_in_at_one_moment_is_not_a_fault():
    out = motion_check.geometry([at(0.4, line(x=-200)), at(1.5, line()), at(2.85, line())], W, H)
    assert out == []


def test_a_line_flying_across_the_edge_over_three_moments_is_not_a_fault():
    moving = [at(0.2, line(x=-300)), at(0.4, line(x=-200)), at(0.6, line(x=-100)), at(2.85, line())]
    assert motion_check.geometry(moving, W, H) == []
    standing = [at(0.2, line(x=-100)), at(0.4, line(x=-100)), at(2.85, line())]
    assert [f["check"] for f in motion_check.geometry(standing, W, H)] == ["cut off"]   # standing cut off at two moments


@pytest.mark.parametrize("box, band", [({"y": 100}, "top 12 %"), ({"y": 1700}, "bottom 15 %"), ({"x": 500, "w": 520}, "right 10 %")])
def test_a_line_in_a_9_16_unsafe_band_should_be_fixed(box, band):
    out = motion_check.geometry([at(2.85, line(**box))], W, H)
    assert [(f["p"], f["check"]) for f in out] == [(1, "safe area")] and band in out[0]["line"]
    assert not any(f["check"] == "safe area" for f in motion_check.geometry([at(2.85, line(**box))], 1920, 1080))   # only 9:16


def test_a_line_under_4_percent_of_the_width_is_too_small():
    out = motion_check.geometry([at(2.85, line(size=30, h=36))], W, H)
    assert [(f["p"], f["check"]) for f in out] == [(1, "too small")] and "about 10 px on a phone" in out[0]["line"]
    assert motion_check.geometry([at(2.85, line(size=44))], W, H) == []


def test_contrast_needs_4_5_for_a_small_line_and_3_for_a_large_one():
    small = motion_check.geometry([at(2.85, line(size=60, contrast=3.6))], W, H)
    assert [(f["p"], f["check"]) for f in small] == [(1, "contrast")] and "needs 4.5:1" in small[0]["line"]
    assert motion_check.geometry([at(2.85, line(size=120, contrast=3.6))], W, H) == []   # large: 3:1
    assert motion_check.geometry([at(2.85, line(size=120, contrast=2.4))], W, H)[0]["check"] == "contrast"
    assert motion_check.geometry([at(2.85, line(size=60, contrast=2.0, opacity=0.5))], W, H) == []   # mid-fade: not read


def test_a_blank_frame_is_empty_except_in_a_planned_fade():
    frames = [(0.0, True), (0.2, False), (1.4, True), (1.6, True), (1.8, False)]
    out = motion_check.blanks(frames, 3.0)
    assert [(f["p"], f["check"], f["at"]) for f in out] == [(0, "empty", 0.0), (0, "empty", 1.4)]
    assert "from 1.4 s to 1.6 s" in out[1]["line"]
    assert [f["at"] for f in motion_check.blanks(frames, 3.0, fade_in=True)] == [1.4]
    assert motion_check.blanks([(2.8, True)], 3.0, fade_out=True) == []


def test_no_change_for_more_than_1_2_s_is_still_too_long():
    out = motion_check.freezes([(1.0, 1.6), (0.0, 1.0)])
    assert [(f["p"], f["check"], f["at"]) for f in out] == [(1, "still too long", 1.0)]
    assert motion_check.freezes([(1.0, 1.6)], blank_at=[1.4]) == []   # a blank stretch is Empty's


def test_missing_media_and_the_spec_differences_are_must_fix():
    assert motion_check.missing(["assets/logo.png"])[0] == {"p": 0, "check": "missing media", "at": None,
                                                           "line": "Missing media: assets/logo.png did not load."}
    lines = motion_spec.differences(SPEC, {"seconds": 6, "width": 1920, "height": 1080, "text": "<h1>EMBR</h1>"})
    faults = motion_gate.spec_faults(lines)
    assert {f["check"] for f in faults} == {"wrong frame", "words differ"} and all(f["p"] == 0 for f in faults)
    assert motion_gate.spec_faults(["Route: planned html page, made as a built-in card."])[0]["p"] == 1


def test_the_notes_are_one_line_each_must_fix_first():
    faults = [motion_check.fault(1, "contrast", 2.1, "Contrast: x."), motion_check.fault(0, "cut off", 2.85, "Cut off: y.")]
    note = motion_gate.block(faults)
    assert note.splitlines()[1:3] == ["- must fix · 2.85 s · Cut off: y.", "- should fix · 2.1 s · Contrast: x."]
    assert "Fix every \"must fix\"" in note
    assert motion_gate.block([]) == "Studio's checks by code (free): no fault found."


def test_the_moments_default_to_the_3_s_ending_and_follow_the_spec():
    assert motion_check.moments(None, 3) == [0.0, 0.4, 0.9, 1.5, 2.1, 2.85]
    assert motion_check.moments(None, 6) == [0.0, 0.8, 1.8, 3.0, 4.2, 5.7]
    assert motion_check.moments([{"at": "1.2 s"}, 9], 3) == [1.2, 2.967]
    assert motion_check.fades({"transition_in": "a fade from black"}) == (True, False)
    assert motion_check.clean({"moments": [1, "x", True], "fade_in": 1}) == {"moments": [1.0], "fade_in": True, "fade_out": False}


# ---------------------------------------------------------------- Part 1: the real measuring (free, local Chrome)

def tool_ready():
    return motion._headless_shell() is not None and bool(motion.node_path("")) and motion.RUNTIME.is_file()


PAGE = """<!doctype html><html><head><meta charset="utf-8"><script src="gsap.min.js"></script>
<style>html,body{{margin:0;background:#202020}}#root{{position:relative;width:1080px;height:1920px;overflow:hidden;background:#202020}}
p{{position:absolute;margin:0;font:700 {size}px sans-serif;white-space:nowrap}}</style></head>
<body><div id="root" data-composition-id="main" data-width="1080" data-height="1920" data-duration="3" data-start="0">
<p style="left:300px;top:800px;color:#fff">GOOD</p>
<p style="left:820px;top:1000px;color:#fff">CUTOFF</p>
<p style="left:300px;top:1200px;color:#fff;font-size:24px">tiny words</p>
<p style="left:300px;top:1300px;color:#3a3a3a;font-size:60px">low</p>
<img src="assets/missing.png" style="position:absolute;left:0;top:0;width:10px">
</div><script>window.__timelines={{}};window.__timelines.main=gsap.timeline({{paused:true}}).to("#root",{{opacity:1,duration:3}},0);</script>
</body></html>"""


@pytest.mark.skipif(not tool_ready(), reason="HyperFrames' Chrome is not on this machine")
def test_the_probe_finds_each_fault_on_a_small_page(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "index.html").write_text(PAGE.format(size=110), encoding="utf-8")
    (project / "gsap.min.js").write_bytes((motion.GSAP_DIST / "gsap.min.js").read_bytes())
    faults, skipped = asyncio.run(motion_check.run(project, None, W, H, 3, {}, motion.node_path(""), motion._headless_shell(),
                                                   motion.RUNTIME, tmp_path / "work"))
    assert skipped == ""
    found = {(f["check"], f["line"].split("“")[1].split("”")[0] if "“" in f["line"] else "") for f in faults}
    assert ("cut off", "CUTOFF") in found
    assert ("too small", "tiny words") in found
    assert ("contrast", "low") in found
    assert any(f["check"] == "missing media" and "missing.png" in f["line"] for f in faults)
    assert not any("GOOD" in f["line"] for f in faults)


def make_video(path, filters):
    asyncio.run(media._ffmpeg("-y", "-f", "lavfi", "-i", filters, "-t", "3", "-pix_fmt", "yuv420p", str(path)))
    return path


def test_a_video_that_holds_still_or_goes_blank_is_found(tmp_path):
    still = make_video(tmp_path / "still.mp4", "color=c=gray:s=180x320:d=3,drawbox=x=20:y=20:w=60:h=60:c=white:t=fill")
    out = asyncio.run(motion_check.video_faults(still, 3.0))
    assert [f["check"] for f in out] == ["still too long"]
    blank = make_video(tmp_path / "blank.mp4", "color=c=black:s=180x320:d=3")
    out = asyncio.run(motion_check.video_faults(blank, 3.0))
    assert [f["check"] for f in out] == ["empty"]
    moving = make_video(tmp_path / "moving.mp4", "testsrc=s=180x320:d=3:r=30")
    assert asyncio.run(motion_check.video_faults(moving, 3.0)) == []
    strip = asyncio.run(motion_check.strip(moving, motion_check.moments(None, 3), tmp_path / "strip.jpg"))
    from PIL import Image
    with Image.open(strip) as im:
        assert im.width > 5 * motion_check.STRIP_FRAME   # six frames side by side


# ---------------------------------------------------------------- Part 2: the gate (pure)

P0 = [motion_check.fault(0, "cut off", 2.85, "Cut off: “EMBER” leaves the frame at the right.")]


def test_standard_and_final_look_at_stills_before_the_first_video_and_draft_is_never_held():
    for level in ("standard", "final"):
        refusal, kept = motion_gate.before_video({}, level, 1.0)
        assert refusal.startswith("Not rendered yet: at {} look at stills".format(level.capitalize()))
        assert motion_gate.before_video(kept, level, 1.0)[0] == ""          # refused once
        assert motion_gate.before_video({"stills": 1}, level, 1.0)[0] == ""  # stills made: it has looked
    assert motion_gate.before_video({}, "draft", 1.0)[0] == ""
    assert motion_gate.before_video({}, "standard", 1.0, project_render=False)[0] == ""   # a single page has no stills


def test_the_round_limit_stops_and_names_the_choices():
    kept = {"renders": 1, "stills": 1}
    note, kept = motion_gate.after_video(kept, 7, P0, 30, "standard", 1.0)
    assert note == "" and kept["p0"] and "stopped" not in kept               # the first render: one fix round left
    kept["renders"] = 2
    note, kept = motion_gate.after_video(kept, 8, P0, 30, "standard", 1.0)
    assert "used up (Standard allows 1 fix round)" in note and motion_gate.CHOICES in note and kept["stopped"] == 1.0
    refusal, _ = motion_gate.before_video(kept, "standard", 1.0)
    assert refusal.startswith("Not rendered: the fixes for this piece are used up")
    assert motion_gate.before_video(kept, "standard", 2.0)[0] == ""          # the user's next message: one more try
    final = {"renders": 2, "stills": 1}
    assert motion_gate.after_video(final, 9, P0, 30, "final", 1.0)[0] == ""  # Final has two rounds
    fixed, kept = motion_gate.after_video({"renders": 2}, 9, [], 30, "standard", 1.0)
    assert fixed == "" and kept["p0"] == [] and "stopped" not in kept   # clean: nothing to ask, nothing stopped
    note, kept = motion_gate.after_video({"renders": 9}, 9, P0, 30, "draft", 1.0)
    assert note == "" and kept["p0"] == []                                   # Draft never held


def test_four_minutes_of_render_time_stop_the_fixes():
    note, kept = motion_gate.after_video({"renders": 1, "seconds": 200}, 7, P0, 50, "final", 1.0)
    assert "4 minutes of render time" in note and kept["seconds"] == 250


def test_the_cut_holds_a_p0_ending_and_lets_a_fixed_one_through():
    marks = {"end": {"renders": 1, "item": 7, "p0": ["Cut off: x."]}}
    held, marks = motion_gate.at_cut(marks, 7, "standard", 1.0)
    assert "still has a must-fix fault: Cut off: x." in held and "Fix the ending" in held
    again, marks = motion_gate.at_cut(marks, 7, "standard", 1.0)
    assert again.endswith("fix it first.")                                   # still held, the short reason
    used = {"end": {"renders": 2, "item": 8, "p0": ["Empty: y."]}}
    held, used = motion_gate.at_cut(used, 8, "standard", 1.0)
    assert motion_gate.CHOICES in held
    assert motion_gate.CHOICES in motion_gate.at_cut(used, 8, "standard", 1.0)[0]   # the same turn: ask first
    assert motion_gate.at_cut(used, 8, "standard", 2.0)[0] == ""             # the user's answer: Keep it
    assert motion_gate.at_cut({"end": {"renders": 2, "item": 9, "p0": []}}, 9, "standard", 1.0)[0] == ""


def test_a_draft_piece_is_not_held_under_a_standard_run():
    _, kept = motion_gate.after_video({"renders": 1}, 7, P0, 30, "draft", 1.0)
    assert kept["gate_level"] == "draft" and kept["p0"] == []
    assert motion_gate.at_cut({"end": dict(kept, p0=["Cut off: x."])}, 7, "standard", 1.0)[0] == ""   # its own level wins
    _, kept = motion_gate.after_video({"renders": 1}, 7, P0, 30, "final", 1.0)
    assert motion_gate.at_cut({"end": kept}, 7, "draft", 1.0)[0]            # a Final piece under a Draft run is held


# ---------------------------------------------------------------- Part 2: in the studio (the agent's turns played)

def fake_render(client, monkeypatch, me, project, filename, checks):
    """film.queue makes one video or still; its context holds the checks given (one list per render, in order)."""
    from scene.api import film
    renders = []

    def queue(request, user, body, module=None):
        renders.append(body)
        job = "job-{}".format(len(renders))
        client.app.state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
                                "VALUES (?, ?, 'Motion page', 'edit/html', 'video', '{}', 'done', 1)", (job, me["id"]))
        kind = "image" if body.get("frames") else "video"
        made = item(client, me["id"], project, kind, "Style frame · 1 s" if kind == "image" else "Motion page", filename, job=job)
        faults = checks[min(len(renders), len(checks)) - 1]
        client.app.state.db.run("UPDATE generations SET context = ? WHERE id = ?",
                                (json.dumps({"duration": 3, "width": W, "height": H,
                                            "checks": faults if isinstance(faults, dict) else {"faults": faults}}), made))
        return {"job": job, "name": "Motion page"}

    async def finished(state, job):
        return {"status": "done"}
    monkeypatch.setattr(film, "queue", queue)
    monkeypatch.setattr(workspace, "_finished", finished)
    return renders


def ending(client, level="Standard"):
    me = register(client)
    project = client.post("/api/projects", json={"name": "Ember"}).json()["id"]
    core.Core(client.app.state.db, me["id"], "", project).write("/motion/spec/ember-ending", dict(SPEC, level=level))
    base = pages.root(client.app.state.assets_dir.parent, me["id"], project)
    pages.write(base, "ember-ending/index.html", '<div data-composition-id="root"><h1>EMBER</h1></div>')
    pages.write(base, "ember-ending/second-opinion.md", "done")   # the motion review is not this test's
    return me, project


def test_a_standard_piece_is_held_until_stills_then_checked_and_stopped(client, monkeypatch):
    me, project = ending(client)
    folder = client.app.state.outputs.folder(me["id"])
    renders = fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name, [[], [], P0, P0])
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client,
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "render_html", "project": "ember-ending", "frames": [0.9, 2.85]},   # misses moments: not counted
                  {"tool": "render_html", "project": "ember-ending", "frames": MOMENTS},
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the ending", "project_id": project, "run": "tab1"})
    first, partial, stills, video, fixed, again = [m["content"] for m in results(seen, "render_html")]
    assert "Not rendered yet: at Standard look at stills" in first
    assert "These stills miss the spec's moments 0 s, 0.4 s, 1.5 s, 2.1 s" in partial
    assert "Studio's checks by code (free): no fault found." in stills and "miss" not in stills
    assert "- must fix · 2.85 s · Cut off:" in video and motion_gate.CHOICES not in video
    assert motion_gate.CHOICES in fixed and "used up" in fixed
    assert "Not rendered: the fixes for this piece are used up" in again
    assert len(renders) == 4                                                  # the refused ones were never queued
    assert renders[0]["motion_check"]["moments"] == [0.0, 0.4, 0.9, 1.5, 2.1, 2.85]


def test_draft_is_never_held(client, monkeypatch):
    me, project = ending(client, "Draft")
    folder = client.app.state.outputs.folder(me["id"])
    renders = fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name, [P0])
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending"},
                  {"tool": "render_html", "project": "ember-ending"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "a quick draft of the ending", "project_id": project, "run": "tab1"})
    one, two = [m["content"] for m in results(seen, "render_html")]
    assert "must fix" in one and "Not rendered" not in two and len(renders) == 2


def test_the_cut_does_not_end_on_a_p0_render_and_takes_a_fixed_one(client, monkeypatch):
    me, project = ending(client)
    folder = client.app.state.outputs.folder(me["id"])
    fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name, [[], P0, []])
    empty_book(monkeypatch)
    state = client.app.state
    hosted(monkeypatch, client,
           {"tool": "render_html", "project": "ember-ending", "frames": MOMENTS},
           {"tool": "render_html", "project": "ember-ending"},
           {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the ending", "project_id": project, "run": "tab1"})
    held_item = state.db.one("SELECT max(id) AS id FROM generations WHERE kind = 'video'")["id"]
    cut = {"tool": "assemble", "name": "EMBER", "uses": [{"item": held_item, "asset": 0, "slot": "end"}],
           "scenes": [{"kind": "end", "heading": "EMBER", "text": "", "items": [], "seconds": 3}]}
    said = lambda seen: " ".join(str(m["content"]) for m in seen[-1] if m["role"] == "user")
    seen = hosted(monkeypatch, client, {"tool": "finish", "reply": "The cut.", "steps": [cut]})
    client.post("/api/agent/plan", json={"instruction": "the cut", "project_id": project, "run": "tab1"})
    assert said(seen).count("still has a must-fix fault: Cut off:") == 1      # held once, as the result the agent reads
    hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending"},
           {"tool": "finish", "reply": "Fixed.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "fix the ending", "project_id": project, "run": "tab1"})
    fixed_item = state.db.one("SELECT max(id) AS id FROM generations WHERE kind = 'video'")["id"]
    assert fixed_item != held_item
    seen = hosted(monkeypatch, client, {"tool": "finish", "reply": "The cut.", "steps": [dict(cut, uses=[{"item": fixed_item, "asset": 0, "slot": "end"}])]})
    client.post("/api/agent/plan", json={"instruction": "the cut", "project_id": project, "run": "tab1"})
    assert "must-fix" not in said(seen)


# ---------------------------------------------------------------- Master 3's review

def test_a_cut_on_an_earlier_faulty_render_is_held_too():
    _, kept = motion_gate.after_video({"renders": 1}, 7, P0, 30, "standard", 1.0)
    _, kept = motion_gate.after_video(dict(kept, renders=1), 8, [], 30, "standard", 1.0)   # a clean later render
    held, _ = motion_gate.at_cut({"end": kept}, 7, "standard", 1.0)
    assert "item 7" in held and "Cut off" in held
    assert motion_gate.at_cut({"end": kept}, 8, "standard", 1.0)[0] == ""


def test_the_time_left_is_the_ceiling_less_the_render_time():
    assert motion_gate.time_left({"seconds": 200}) == 40 and motion_gate.time_left({}) == motion_gate.TIME_CEILING
    assert motion_check.clean({"limit": 45})["limit"] == 45.0


def test_produce_runs_the_checks_after_the_render_lock_and_gives_them_back(tmp_path, monkeypatch):
    seen = {}

    def filled(project, fill, name, values):
        project.mkdir(parents=True)
        (project / "index.html").write_text("<p>x</p>")

    async def run(command, folder, *a, **k):
        Path(command[command.index("--output") + 1]).write_bytes(b"video")
        return ""

    async def probe(path):
        return {"seconds": 3.0, "width": W, "height": H, "audio": False}

    async def checks_run(project, video, width, height, seconds, settings, *a, **k):
        seen["locked"] = motion._one_at_a_time.locked()
        seen["settings"] = settings
        return [motion_check.fault(0, "cut off", 2.85, "Cut off: x.")], ""

    async def no_strip(*a, **k):
        return None
    monkeypatch.setattr(motion, "_filled", filled)
    monkeypatch.setattr(motion, "_run", run)
    monkeypatch.setattr(motion.media, "probe", probe)
    monkeypatch.setattr(motion_check, "run", checks_run)
    monkeypatch.setattr(motion, "_strip", no_strip)
    made = asyncio.run(motion._produce(None, {}, tmp_path / "out.mp4", 30, "Page", "", tmp_path, checks={"moments": [1.5]}))
    assert made["checks"]["faults"][0]["line"] == "Cut off: x." and seen["locked"] is False   # no render waits on them
    assert seen["settings"] == {"moments": [1.5]}
    plain = asyncio.run(motion._produce(None, {}, tmp_path / "out2.mp4", 30, "Page", "", tmp_path))
    assert "checks" not in plain                                                  # checks=None: none run


def test_the_checks_have_one_time_limit(tmp_path, monkeypatch):
    async def slow(*a, **k):
        await asyncio.sleep(30)
    monkeypatch.setattr(motion, "_checked", slow)
    monkeypatch.setattr(motion, "CHECKS_MOST_SECONDS", 0.2)
    found, strip = asyncio.run(motion._checked_whole(tmp_path, None, W, H, 3, {"limit": 0.2}, "", tmp_path))
    assert found["skipped"].startswith("not checked: the checks took longer") and strip is None


def test_an_agent_render_is_checked_and_a_batch_row_is_not(tmp_path, monkeypatch):
    from scene import edits, film_templates
    given = []

    async def render_project(*a, **k):
        given.append(k.get("checks"))
        return {"seconds": 3, "width": W, "height": H, "files": [], "each": []}
    monkeypatch.setattr(edits.motion, "render_project", render_project)
    monkeypatch.setattr(film_templates, "read_folder", lambda folder: {})
    base = {"project_dir": str(tmp_path), "fps": 30, "format": "mp4"}
    asyncio.run(edits._html(dict(base, motion_check={"moments": [1.0]}), None, tmp_path / "t.mp4", "", tmp_path))
    asyncio.run(edits._html(dict(base, variables={"name": "A"}), None, tmp_path / "t.mp4", "", tmp_path))
    assert given == [{"moments": [1.0]}, None]


def test_an_automatic_continue_is_not_the_users_answer(client, monkeypatch):
    me, project = ending(client)
    folder = client.app.state.outputs.folder(me["id"])
    renders = fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name, [[], P0, P0, P0])
    empty_book(monkeypatch)
    hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending", "frames": MOMENTS},
           {"tool": "render_html", "project": "ember-ending"}, {"tool": "render_html", "project": "ember-ending"},
           {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the ending", "project_id": project, "run": "tab1"})
    assert len(renders) == 3                                                   # stills, then the first render and its fix
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "Continue the run", "auto": True, "project_id": project, "run": "tab1"})
    assert "Not rendered: the fixes for this piece are used up" in results(seen, "render_html")[0]["content"] and len(renders) == 3
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "Try once more", "project_id": project, "run": "tab1"})
    assert len(renders) == 4                                                   # the user's own answer: one more


def test_at_final_checks_that_could_not_run_are_said(client, monkeypatch):
    me, project = ending(client, "Final")
    folder = client.app.state.outputs.folder(me["id"])
    fake_render(client, monkeypatch, me, project, clip_file(folder, "end.mp4", 1).name,
                [[], {"faults": [], "skipped": "words not measured: the machine's queue was busy"}])
    empty_book(monkeypatch)
    seen = hosted(monkeypatch, client, {"tool": "render_html", "project": "ember-ending", "frames": MOMENTS},
                  {"tool": "render_html", "project": "ember-ending"}, {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "render the ending", "project_id": project, "run": "tab1"})
    video = results(seen, "render_html")[1]["content"]
    assert "At Final the code checks could not run in full (words not measured: the machine's queue was busy)" in video
