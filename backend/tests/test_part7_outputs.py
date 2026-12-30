"""Task 21 Part 7: export choices (exports.py), small changes without a rebuild and the film made again one scene at a
time (retouch.py), and their security: no extra option, path, link or another person's file gets through."""

from orgs_help import delete_for_good  # Task 55: a deleted project goes to Recently deleted first
import asyncio
import json
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from scene import exports, layers, media, motion, pages, premiere, retouch
from test_api import register
from test_motion_batch import _module, scripted_tool

ready = motion.status()["ready"]
needs_hyperframes = pytest.mark.skipif(not ready, reason="HyperFrames is not installed here")


def run(coro):
    return asyncio.run(coro)


# A film of three scenes of 1 s, each its own file: the spelling mistake is in the second.
INDEX = """<!doctype html><html><head><meta charset="UTF-8">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{margin:0;width:320px;height:180px;overflow:hidden;background:#0b0d1a}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="3" data-width="320" data-height="180"
     data-composition-variables='[{"id":"tagline","type":"string","label":"Tagline","default":"Fresh every day"}]'>
 <div id="s1" data-composition-id="one" data-composition-src="compositions/one.html" data-start="0" data-duration="1" data-track-index="1" data-width="320" data-height="180"></div>
 <div id="s2" data-composition-id="two" data-composition-src="compositions/two.html" data-start="1" data-duration="1" data-track-index="1" data-width="320" data-height="180"></div>
 <div id="s3" data-composition-id="three" data-composition-src="compositions/three.html" data-start="2" data-duration="1" data-track-index="1" data-width="320" data-height="180"></div>
 <audio id="pop" class="clip" src="assets/sfx/pop.mp3" data-start="0.2" data-duration="0.3" data-volume="0.8" data-track-index="3"></audio>
</div>
<script>window.__timelines = window.__timelines || {}; window.__timelines["main"] = gsap.timeline({ paused: true });</script>
</body></html>"""


def scene(cid, words, ground):
    return """<template><style>#root{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:%s}
  .t{font-family:"Montserrat";font-weight:800;font-size:28px;color:#ffffff}</style>
  <div id="root" data-composition-id="%s" data-width="320" data-height="180">
    <div id="%s-t" class="clip t" data-start="0" data-duration="1">%s</div></div>
  <script>const tl = gsap.timeline({ paused: true });
    tl.fromTo("#%s-t", { y: 20, opacity: 0 }, { y: 0, opacity: 1, duration: 0.4, ease: "expo.out" }, 0);
    window.__timelines["%s"] = tl;</script></template>""" % (ground, cid, cid, words, cid, cid)


def project(base, second="Recieve it today"):
    pages.write(base, "launch/index.html", INDEX)
    pages.write(base, "launch/compositions/one.html", scene("one", "Kesar Chai", "#7a2a8f"))
    pages.write(base, "launch/compositions/two.html", scene("two", second, "#2a6f8f"))
    pages.write(base, "launch/compositions/three.html", scene("three", "Order now", "#8f5a2a"))
    return Path(base) / "launch"


def md5s(path):
    said = subprocess.run([media.ffmpeg_path(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
                          capture_output=True, text=True)
    return [line.rsplit(",", 1)[-1].strip() for line in said.stdout.splitlines() if line and not line.startswith("#")]


def psnr(a, b):
    said = subprocess.run([media.ffmpeg_path(), "-hide_banner", "-i", str(a), "-i", str(b), "-filter_complex",
                           "[0:v]settb=1/90000,setpts=N/30/TB[x];[1:v]settb=1/90000,setpts=N/30/TB[y];[x][y]psnr", "-f", "null", "-"],
                          capture_output=True, text=True)
    line = next(l for l in said.stderr.splitlines() if "PSNR" in l and "average:" in l)
    value = line.split("average:")[1].split()[0]
    return 999.0 if value == "inf" else float(value)


# ---------------------------------------------------------------- export choices

def test_the_export_choices_are_a_fixed_list():
    assert exports.choice({"format": "mov", "size": "4k", "fps": 60}) == {"format": "mov", "size": "4k", "fps": 60}
    assert exports.choice({}) == {"format": "mp4", "size": "same", "fps": None}
    for bad, words in (({"format": "mp4 --gpu"}, "format is one of"), ({"format": "hls"}, "format is one of"),
                       ({"size": "4k --output C:/x.mp4"}, "size is one of"), ({"size": "../../x"}, "size is one of"),
                       ({"fps": "60 --gpu"}, "fps is one of"), ({"fps": 120}, "fps is one of"), ({"fps": True}, "fps is one of"),
                       ({"format": "gif", "size": "4k"}, "at most 1080p"), ({"format": "gif", "fps": 60}, "at most 50")):
        with pytest.raises(exports.ExportError, match=words):
            exports.choice(bad)


def test_a_bigger_size_is_drawn_again_never_blown_up():
    # a whole multiple of the page: HyperFrames' own preset, drawn at that density
    assert exports.plan(1920, 1080, "4k") == {"width": 3840, "height": 2160, "preset": "landscape-4k", "render": (3840, 2160),
                                              "down": None, "bigger": True}
    assert exports.plan(1080, 1920, "1080p")["preset"] is None   # its own size
    # 1440p has no preset: drawn at 4K, brought down (never up)
    assert exports.plan(1920, 1080, "1440p") == {"width": 2560, "height": 1440, "preset": "landscape-4k", "render": (3840, 2160),
                                                 "down": (2560, 1440), "bigger": True}
    assert exports.plan(1080, 1920, "1440p")["render"] == (2160, 3840) and exports.plan(1080, 1080, "4k")["preset"] == "square-4k"
    assert exports.plan(3840, 2160, "1080p")["bigger"] is False   # a 4K page brought down
    with pytest.raises(exports.ExportError, match="16:9, 9:16 and square"):
        exports.plan(1080, 1350, "4k")   # 4:5 has no preset: only its own size
    assert exports.plan(1080, 1350, "same")["width"] == 1080


def test_mov_and_frames_check_the_disk_first(monkeypatch, tmp_path):
    monkeypatch.setattr(premiere, "free_bytes", lambda folder: 3 * 1024 ** 3)
    how = exports.plan(1920, 1080, "4k")
    with pytest.raises(exports.ExportError, match=r"isn't enough free disk for this MOV \(\d+\.\d GB needed, 3\.0 GB free\)"):
        exports.check_disk("mov", how, 20, 30, tmp_path)
    with pytest.raises(exports.ExportError, match="set of PNG frames"):
        exports.check_disk("frames", how, 20, 30, tmp_path)
    exports.check_disk("mp4", how, 20, 30, tmp_path)   # an MP4 is small: not checked


def test_only_a_page_film_is_exported():
    assert exports.exportable({"workflow": "edit/html", "settings": {"html": "<html>"}}) == ""
    assert exports.exportable({"workflow": "edit/html", "settings": {"project_dir": "x", "frames": [1]}}).startswith("These are stills")
    assert "downloaded as it is" in exports.exportable({"workflow": "video/kling", "settings": {}})


# ---------------------------------------------------------------- small changes

def test_a_change_is_checked_before_anything_is_changed():
    assert retouch.check([{"op": "text", "find": "Recieve", "to": "Receive"}])[0] == \
        {"op": "text", "find": "Recieve", "to": "Receive", "all": False, "file": None}
    for change, words in (({"op": "volume", "clip": "#pop --dir C:/Windows", "volume": 1}, "clip is the clip's id"),
                          ({"op": "move", "clip": "pop; rm -rf", "at": 1}, "clip is the clip's id"),
                          ({"op": "move", "clip": "#pop", "at": "1 --overwrite"}, "number of seconds"),
                          ({"op": "trim", "clip": "#pop"}, "start, end or duration"),
                          ({"op": "volume", "clip": "#pop", "volume": 9}, "from 0 to 3.98"),
                          ({"op": "text", "find": "Recieve", "to": "<img src=x onerror=alert(1)>"}, "no HTML"),
                          ({"op": "text", "find": "<script>", "to": "x"}, "no HTML"),
                          ({"op": "text", "find": "a", "to": "b", "file": "../../other/index.html"}, "can't be part of a path"),
                          ({"op": "text", "find": "a", "to": "b", "file": "C:/x/index.html"}, "can't be part of a path"),
                          ({"op": "text", "find": "a", "to": "b", "dir": "C:/"}, "no field called dir"),
                          ({"op": "colour", "from": "red", "to": "#fff"}, "#rrggbb"),
                          ({"op": "variable", "name": "x", "value": "<b>"}, "no HTML"),
                          ({"op": "shell", "argv": ["x"]}, "op is one of")):
        with pytest.raises(retouch.RetouchError, match=words):
            retouch.check([change])
    with pytest.raises(retouch.RetouchError, match="1 to 20"):
        retouch.check([{"op": "text", "find": "a", "to": "b"}] * 21)


def test_words_colours_and_variables_change_and_undo(tmp_path):
    folder = project(tmp_path / "store")
    history = tmp_path / "history"
    before = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    done = run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Recieve", "to": "Receive"}], history))
    assert done["files"] == ["compositions/two.html"] and done["undo"] == 1
    after = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert {k for k in after if after[k] != before[k]} == {"compositions/two.html"}   # nothing else touched, byte for byte
    assert b"Receive it today" in after["compositions/two.html"]
    # the words only: a script's string and an attribute with the same letters stay
    pages.write(tmp_path / "store", "launch/compositions/one.html",
                scene("one", "Kesar Chai", "#7a2a8f").replace("</script>", 'const said = "Kesar Chai";</script>')
                .replace('class="clip t"', 'class="clip t" title="Kesar Chai"'))
    run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Kesar Chai", "to": "Kesar & Chai"}], history))
    one = (folder / "compositions" / "one.html").read_text()
    assert ">Kesar &amp; Chai<" in one and 'const said = "Kesar Chai"' in one and 'title="Kesar Chai"' in one
    # in more than one place: named, or all
    pages.write(tmp_path / "store", "launch/compositions/three.html", scene("three", "Order now. Order", "#8f5a2a"))
    with pytest.raises(retouch.RetouchError, match="there 2 times"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Order", "to": "Buy"}], history))
    pages.write(tmp_path / "store", "launch/compositions/three.html", scene("three", "Order now", "#8f5a2a"))
    with pytest.raises(retouch.RetouchError, match="not in the words"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Nowhere", "to": "x"}], history))
    # all or none: the second change fails, so the first is not made either
    with pytest.raises(retouch.RetouchError):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "colour", "from": "#2a6f8f", "to": "#123456"},
                                                          {"op": "colour", "from": "#abcdef", "to": "#000000"}], history))
    assert "#2a6f8f" in (folder / "compositions" / "two.html").read_text()
    run(retouch.change(tmp_path / "store", "launch", [{"op": "colour", "from": "#2A6F8F", "to": "#123456"}], history))
    assert "#123456" in (folder / "compositions" / "two.html").read_text()
    done = run(retouch.change(tmp_path / "store", "launch", [{"op": "variable", "name": "tagline", "value": "Fresh & hot"}], history))
    assert done["files"] == ["index.html"]
    assert '"default": "Fresh &amp; hot"' in (folder / "index.html").read_text()
    with pytest.raises(retouch.RetouchError, match="declares no variable"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "variable", "name": "nope", "value": "x"}], history))
    # undo, newest first, back to the very bytes
    for _ in range(4):
        retouch.undo(tmp_path / "store", "launch", history)
    assert (folder / "compositions" / "two.html").read_bytes() == before["compositions/two.html"]
    assert (folder / "index.html").read_bytes() == before["index.html"]
    with pytest.raises(retouch.RetouchError, match="no change of launch to undo"):
        retouch.undo(tmp_path / "store", "launch", history)


@needs_hyperframes
def test_a_clips_time_volume_and_split_go_through_hyperframes_timeline(tmp_path):
    folder = project(tmp_path / "store")
    history = tmp_path / "history"
    done = run(retouch.change(tmp_path / "store", "launch", [{"op": "volume", "clip": "#pop", "volume": 0.4},
                                                              {"op": "move", "clip": "pop", "at": 1.5},
                                                              {"op": "split", "clip": "#s3", "at": 2.5}], history))
    page = (folder / "index.html").read_text()
    assert done["files"] == ["index.html"] and 'data-volume="0.4"' in page and 'data-start="1.5"' in page
    assert 'id="s3-2"' in page and not (folder / ".hyperframes").exists()   # HyperFrames' own backups are not kept in the project
    with pytest.raises(retouch.RetouchError, match="HyperFrames refused it"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "move", "clip": "#nope", "at": 1}], history))
    retouch.undo(tmp_path / "store", "launch", history)
    assert (folder / "index.html").read_text() == INDEX


def test_only_a_change_of_a_scenes_words_and_colours_renders_one_scene(tmp_path):
    kept = project(tmp_path / "kept")
    now = project(tmp_path / "now", second="Receive it today")
    assert retouch.scenes_changed(now, kept) == (["compositions/two.html"], "")
    pages.write(tmp_path / "now", "launch/compositions/two.html", scene("two", "Receive it today", "#123456"))
    assert retouch.scenes_changed(now, kept)[0] == ["compositions/two.html"]   # a colour too
    pages.write(tmp_path / "now", "launch/compositions/two.html", scene("two", "Receive", "#2a6f8f").replace("0.4", "0.8"))
    assert retouch.scenes_changed(now, kept)[0] is None   # its timing: not words or colours
    pages.write(tmp_path / "now", "launch/compositions/two.html", scene("two", "Recieve it today", "#2a6f8f"))
    pages.write(tmp_path / "now", "launch/index.html", INDEX.replace('data-volume="0.8"', 'data-volume="0.5"'))
    assert retouch.scenes_changed(now, kept) == (None, "index.html changed, which can touch the whole film")
    # the span widened to the old film's keyframes
    assert retouch.widen(1.0, 2.0, [0.0, 1.0, 2.0, 3.0], 3.0) == (1.0, 2.0)
    assert retouch.widen(1.2, 1.9, [0.0, 1.0, 2.0], 3.0) == (1.0, 2.0)
    assert retouch.widen(2.5, 3.0, [0.0, 2.0], 3.0) == (2.0, 3.0)


# ---------------------------------------------------------------- the agent: a spelling fix (the Done-when)

def _render(client, module, call):
    return scripted_tool(client, "render_html", call, module)


def _film_of(client, me, said):
    item = int(said.split("item ", 1)[1].split(" ", 1)[0])
    row = client.app.state.db.one("SELECT * FROM generations WHERE id = ?", (item,))
    return item, client.app.state.outputs.folder(me["id"]) / row["filename"], json.loads(row["context"])


@needs_hyperframes
def test_done_when_a_spelling_fix_costs_almost_nothing_and_changes_nothing_else(client, monkeypatch):
    """Fixing a spelling mistake in a finished film: no page writer (no Claude call of the studio's), one scene drawn
    again, and every frame of the other scenes bit for bit the old film's; the fixed scene as a whole render draws it."""
    me = register(client)
    module = _module(client, "Kesar")
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    project(base)

    async def no_writer(*a, **k):
        raise AssertionError("the page writer was called for a spelling fix")
    monkeypatch.setattr(client.app.state.agent, "build_pages", no_writer)
    monkeypatch.setattr(client.app.state.agent, "second_opinion", no_writer)

    first = _render(client, module, {"project": "launch", "fps": 30, "review": False})
    old, old_path, _ = _film_of(client, me, first)
    assert layers.rendered_dir(client.app.state.outputs.folder(me["id"]), old).joinpath("compositions", "two.html").is_file()

    said = scripted_tool(client, "page_change", {"project": "launch", "changes": [
        {"op": "text", "find": "Recieve", "to": "Receive"}]}, module)
    assert '"files": ["compositions/two.html"]' in said and "render_html" in said
    started = time.monotonic()
    second = _render(client, module, {"project": "launch", "fps": 30, "update": old})
    quick = time.monotonic() - started
    new, new_path, context = _film_of(client, me, second)
    assert new != old and context["rendered"]["scenes"] == ["compositions/two.html"], context
    assert context["rendered"]["span"] == [1.0, 2.0] and "Only compositions/two.html was rendered again" in context["notes"][0]

    whole = client.app.state.outputs.folder(me["id"]) / "whole.mp4"
    run(motion.render_project(base / "launch", whole, 30, review=False))
    was, now, full = md5s(old_path), md5s(new_path), md5s(whole)
    assert len(was) == len(now) == len(full) == 90
    assert now[:30] == was[:30] and now[60:] == was[60:]   # the other scenes: the old film's frames, bit for bit
    assert full[:30] == was[:30] and full[60:] == was[60:]   # (and a whole render draws them the same)
    assert now[30:60] != was[30:60]   # the fixed scene is new...
    assert psnr(new_path, whole) > 45   # ...and as a whole render draws it (only the encoder's noise)
    assert old_path.is_file()   # the old film stays: the change can be undone
    undone = scripted_tool(client, "page_change", {"project": "launch", "op": "undo"}, module)
    assert '"undone"' in undone and "Recieve" in undone
    assert "Recieve it today" in (base / "launch" / "compositions" / "two.html").read_text()
    print("one-scene update took {:.1f} s".format(quick))


@needs_hyperframes
def test_a_change_that_touches_the_whole_film_renders_it_whole(client):
    me = register(client)
    module = _module(client, "Kesar")
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    project(base)
    old, _, _ = _film_of(client, me, _render(client, module, {"project": "launch", "fps": 30, "review": False}))
    scripted_tool(client, "page_change", {"project": "launch", "changes": [{"op": "variable", "name": "tagline", "value": "Hot"}]}, module)
    _, _, context = _film_of(client, me, _render(client, module, {"project": "launch", "fps": 30, "update": old}))
    assert context["rendered"] == {"whole": "index.html changed, which can touch the whole film"}


def test_page_change_and_update_reach_only_the_persons_own(client):
    me = register(client)
    module = _module(client, "Mine")
    project(pages.root(client.app.state.assets_dir.parent, me["id"], module))
    film = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'edit/html', 'video', 'Film', 'f.mp4', ?, '{}', ?, ?)",
        (me["id"], json.dumps({"project_dir": "x", "fps": 30, "format": "mp4"}), time.time(), module))
    client.app.state.outputs.folder(me["id"]).mkdir(parents=True, exist_ok=True)
    (client.app.state.outputs.folder(me["id"]) / "f.mp4").write_bytes(b"\x00")
    other = register(client, email="other@example.com")
    theirs = _module(client, "Theirs")
    pages.write(pages.root(client.app.state.assets_dir.parent, other["id"], theirs), "other/index.html", INDEX)
    told = scripted_tool(client, "page_change", {"project": "launch", "changes": [{"op": "text", "find": "Kesar", "to": "X"}]}, theirs)
    assert "Not changed" in told and "no motion project" in told
    told = scripted_tool(client, "page_change", {"project": "../{}/launch".format(module), "changes": [{"op": "text", "find": "K", "to": "X"}]}, theirs)
    assert "Not changed" in told
    refused = client.post("/api/edit/film", json={"op": "html", "project": "launch", "update": film, "project_id": theirs})
    assert refused.status_code in (400, 403, 404)
    # the export of another person's film
    assert client.get("/api/library/{}/export".format(film)).status_code == 404
    assert client.post("/api/library/{}/export".format(film), json={"format": "mov"}).status_code == 404
    assert client.post("/api/edit/film", json={"op": "export", "video": film, "format": "mp4"}).status_code == 404


def test_export_route_refuses_options_paths_and_other_videos(client):
    me = register(client)
    module = _module(client, "Mine")
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ai.mp4").write_bytes(b"\x00")
    other = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'video/kling', 'video', 'Shot', 'ai.mp4', '{}', '{}', ?, ?)", (me["id"], time.time(), module))
    page = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'edit/html', 'video', 'Page', 'ai.mp4', ?, ?, ?, ?)",
        (me["id"], json.dumps({"html": "<html></html>", "width": 1920, "height": 1080, "fps": 30, "format": "mp4", "duration": 2}),
         json.dumps({"width": 1920, "height": 1080}), time.time(), module))
    said = client.get("/api/library/{}/export".format(other)).json()
    assert said["ok"] is False and "downloaded as it is" in said["why"]
    assert client.post("/api/library/{}/export".format(other), json={"format": "mp4"}).status_code == 400
    choices = client.get("/api/library/{}/export".format(page)).json()
    assert choices["ok"] and [s["size"] for s in choices["sizes"] if s["ok"]] == ["same", "1080p", "1440p", "4k"]
    for body in ({"format": "mp4", "size": "4k --gpu"}, {"format": "mov --output=C:/Windows/x"}, {"format": "png-sequence"},
                 {"format": "mp4", "fps": "60 --browser-gpu"}, {"format": "gif", "size": "4k"}):
        assert client.post("/api/library/{}/export".format(page), json=body).status_code == 400, body
    # the agent's film op: PNG frames are the menu's, and the same list
    refused = client.post("/api/edit/film", json={"op": "export", "video": page, "format": "frames"})
    assert refused.status_code == 400 and "video's menu" in refused.json()["detail"]
    assert client.post("/api/edit/film", json={"op": "export", "video": page, "format": "mp4", "size": "8k"}).status_code == 400


# ---------------------------------------------------------------- exports, rendered

def _page_film(client, me, module, seconds=1):
    """A finished page film (its page kept in its settings, as render_html files it)."""
    page = (INDEX.replace('data-duration="3"', 'data-duration="{}"'.format(seconds))
            .split('<div id="s1"')[0] + '<div id="t" class="clip" data-start="0" data-duration="{}" style="position:absolute;'
            'left:20px;top:60px;font:700 24px Montserrat;color:#ffffff">Kesar Chai</div></div>'.format(seconds) +
            "<script>window.__timelines = window.__timelines || {}; window.__timelines[\"main\"] = gsap.timeline({ paused: true });"
            "</script></body></html>")
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    run(motion.render_page(page, 320, 180, seconds, folder / "page.mp4", 30))
    return client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'edit/html', 'video', 'Kesar card', 'page.mp4', ?, ?, ?, ?)",
        (me["id"], json.dumps({"html": page, "width": 320, "height": 180, "duration": seconds, "fps": 30, "format": "mp4", "media": []}),
         json.dumps({"width": 320, "height": 180}), time.time(), module))


def _wait(client, job, most=600):
    until = time.monotonic() + most
    while time.monotonic() < until:
        said = client.get("/api/export/job/" + job).json()
        if said["status"] not in ("queued", "running"):
            return said
        time.sleep(0.5)
    raise AssertionError("the export did not finish")


@needs_hyperframes
def test_exports_are_made_again_from_the_page(client):
    me = register(client)
    module = _module(client, "Mine")
    film = _page_film(client, me, module)
    folder = client.app.state.outputs.folder(me["id"])
    # a see-through MOV at 1080p (drawn at 6x the page), 25 fps: in the library beside the film
    said = _wait(client, client.post("/api/library/{}/export".format(film), json={"format": "mov", "size": "1080p", "fps": 25}).json()["job"])
    assert said["status"] == "done" and said["item"] and any("sharp" in n for n in said["notes"]), said
    row = client.app.state.db.one("SELECT * FROM generations WHERE id = ?", (said["item"],))
    probe = subprocess.run([str(motion._ffprobe()), "-v", "error", "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate",
                            "-of", "json", str(folder / row["filename"])], capture_output=True, text=True).stdout
    stream = json.loads(probe)["streams"][0]
    assert (stream["codec_name"], stream["width"], stream["height"], stream["r_frame_rate"]) == ("prores", 1920, 1080, "25/1")
    assert stream["pix_fmt"].startswith("yuva")   # see-through
    assert row["project_id"] == module and "see-through MOV · 1920x1080, 25 fps" in row["name"]
    # a GIF
    said = _wait(client, client.post("/api/library/{}/export".format(film), json={"format": "gif", "fps": 24}).json()["job"])
    row = client.app.state.db.one("SELECT * FROM generations WHERE id = ?", (said["item"],))
    assert row["kind"] == "image" and row["filename"].endswith(".gif")
    # PNG frames, 1440p (drawn at 4K, brought down): one ZIP to download once
    said = _wait(client, client.post("/api/library/{}/export".format(film), json={"format": "frames", "size": "1440p"}).json()["job"])
    assert said["status"] == "done" and said["url"].startswith("/api/premiere/"), said
    got = client.get(said["url"])
    assert got.status_code == 200
    zipped = Path(client.app.state.jobs.tmp_dir) / "frames-test.zip"
    zipped.write_bytes(got.content)
    with zipfile.ZipFile(zipped) as z:
        names = z.namelist()
        assert len(names) == 30 and names[0] == "frame_000001.png"
        from PIL import Image
        import io
        with Image.open(io.BytesIO(z.read(names[0]))) as im:
            assert im.size == (2560, 1440)
    assert client.get(said["url"]).status_code == 404   # one download


@needs_hyperframes
def test_a_cancelled_export_leaves_no_half_file(client):
    me = register(client)
    module = _module(client, "Mine")
    film = _page_film(client, me, module, seconds=3)
    folder = client.app.state.outputs.folder(me["id"])
    before = {p.name for p in folder.rglob("*") if p.is_file()}
    job = client.post("/api/library/{}/export".format(film), json={"format": "mov", "size": "4k"}).json()["job"]
    until = time.monotonic() + 120
    while client.get("/api/export/job/" + job).json()["status"] == "queued" and time.monotonic() < until:
        time.sleep(0.2)
    time.sleep(2)
    client.delete("/api/jobs/" + job)
    said = _wait(client, job)
    assert said["status"] == "cancelled"
    assert {p.name for p in folder.rglob("*") if p.is_file()} - before <= {"page.webp"}   # nothing of the export
    tmp = Path(client.app.state.jobs.tmp_dir)
    assert not list(tmp.glob("scene-export-*")) and not list(tmp.rglob("drawn.mov"))


def test_a_mov_the_disk_has_no_room_for_is_refused_before_it_renders(client, monkeypatch):
    me = register(client)
    module = _module(client, "Mine")
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "p.mp4").write_bytes(b"\x00")
    page = INDEX.split('<div id="s1"')[0] + "</div><script>window.__timelines = window.__timelines || {}; " \
        "window.__timelines[\"main\"] = gsap.timeline({ paused: true });</script></body></html>"
    film = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'edit/html', 'video', 'Card', 'p.mp4', ?, '{}', ?, ?)",
        (me["id"], json.dumps({"html": page, "width": 320, "height": 180, "duration": 3, "fps": 30, "format": "mp4", "media": []}),
         time.time(), module))
    monkeypatch.setattr(premiere, "free_bytes", lambda folder: 1024 ** 2)
    rendered = []
    real = motion._run

    async def watching(command, *a, **k):
        rendered.append(command[2:3])
        return await real(command, *a, **k)
    monkeypatch.setattr(motion, "_run", watching)
    said = _wait(client, client.post("/api/library/{}/export".format(film), json={"format": "mov", "size": "4k"}).json()["job"])
    assert said["status"] == "failed" and "isn't enough free disk" in said["error"], said
    assert ["render"] not in rendered


# ---------------------------------------------------------------- review fixes (1-6)

def test_1_undo_is_refused_when_the_page_changed_since(tmp_path):
    project(tmp_path / "store")
    history = tmp_path / "history"
    run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Recieve", "to": "Receive"}], history))
    # the page writer (or page_write, or a project deleted and made again) rewrites the scene afterwards
    pages.write(tmp_path / "store", "launch/compositions/two.html", scene("two", "Brand new work", "#2a6f8f"))
    with pytest.raises(retouch.RetouchError, match="changed since that change"):
        retouch.undo(tmp_path / "store", "launch", history)
    assert "Brand new work" in (tmp_path / "store" / "launch" / "compositions" / "two.html").read_text()   # untouched
    with pytest.raises(retouch.RetouchError, match="no change of launch"):   # and that history is gone
        retouch.undo(tmp_path / "store", "launch", history)


def test_1_page_write_and_a_deleted_module_forget_the_history(client):
    me = register(client)
    module = _module(client, "Mine")
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    project(base)
    said = scripted_tool(client, "page_change", {"project": "launch", "changes": [{"op": "text", "find": "Recieve", "to": "Receive"}]}, module)
    assert '"undo": 1' in said
    scripted_tool(client, "page_write", {"path": "launch/spec.md", "value": "new spec"}, module)
    told = scripted_tool(client, "page_change", {"project": "launch", "op": "undo"}, module)
    assert "Not changed" in told and "no change of launch" in told
    scripted_tool(client, "page_change", {"project": "launch", "changes": [{"op": "text", "find": "Order now", "to": "Buy"}]}, module)
    history = retouch.history_root(client.app.state.assets_dir.parent, me["id"], module)
    assert (history / "launch").is_dir()
    assert delete_for_good(client, module).status_code == 200
    assert not history.exists()


def test_2_an_update_with_other_media_or_another_library_renders_the_whole_film():
    same = [{"name": "bg.mp4", "item": 4}]
    assert retouch._inputs_differ({"old_media": same, "media": same, "old_stamp": retouch.library_stamp()}, None) == ""
    assert "media changed" in retouch._inputs_differ({"old_media": same, "media": [{"name": "bg.mp4", "item": 5}],
                                                      "old_stamp": retouch.library_stamp()}, None)
    assert "library changed" in retouch._inputs_differ({"old_media": same, "media": same, "old_stamp": "0" * 16}, None)
    assert "doesn't say" in retouch._inputs_differ({"old_media": same, "media": same, "old_stamp": None}, None)


def test_3_the_disk_is_checked_again_with_the_render_turn_and_a_gif_has_a_cap(client, monkeypatch):
    me = register(client)
    module = _module(client, "Mine")
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "p.mp4").write_bytes(b"\x00")
    page = INDEX.split('<div id="s1"')[0] + "</div><script>window.__timelines = window.__timelines || {}; " \
        "window.__timelines[\"main\"] = gsap.timeline({ paused: true });</script></body></html>"

    def film(seconds):
        return client.app.state.db.run(
            "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
            "VALUES (?, 'edit/html', 'video', 'Card', 'p.mp4', ?, '{}', ?, ?)",
            (me["id"], json.dumps({"html": page.replace('data-duration="3"', 'data-duration="{}"'.format(seconds)), "width": 320,
                                   "height": 180, "duration": seconds, "fps": 30, "format": "mp4", "media": []}), time.time(), module))
    asked = []

    def room(folder_):   # plenty at the first look, nothing once the render's turn comes
        asked.append(folder_)
        return 10 * 1024 ** 4 if len(asked) <= 2 else 1024
    monkeypatch.setattr(premiere, "free_bytes", room)
    rendered = []
    real = motion._run

    async def watching(command, *a, **k):
        rendered.append(command[2:3])
        return await real(command, *a, **k)
    monkeypatch.setattr(motion, "_run", watching)
    said = _wait(client, client.post("/api/library/{}/export".format(film(3)), json={"format": "mov"}).json()["job"])
    assert said["status"] == "failed" and "isn't enough free disk" in said["error"] and len(asked) == 3, (said, asked)   # two looks early, the third with the turn
    assert ["render"] not in rendered
    assert exports.need_bytes("gif", (1920, 1080), 750) > exports.MARGIN
    said = _wait(client, client.post("/api/library/{}/export".format(film(70)), json={"format": "gif", "fps": 25}).json()["job"])
    assert said["status"] == "failed" and "at most 1500 frames" in said["error"], said


def test_4_a_splice_needs_the_same_decoder_settings(tmp_path):
    def clip(name, params):
        subprocess.run([media.ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=30:duration=1",
                        "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-x264-params", params, str(tmp_path / name)],
                       check=True)
        return tmp_path / name
    a, same, other = clip("a.mp4", "ref=2:bframes=0"), clip("b.mp4", "ref=2:bframes=0"), clip("c.mp4", "ref=4:bframes=0")
    assert retouch._parameter_sets(a) == retouch._parameter_sets(same) and retouch._parameter_sets(a)
    assert retouch._prove_parts(a, same, 0, 1, 30, 1) == ""
    assert "decoder settings" in retouch._prove_parts(a, other, 0, 1, 30, 1)


def test_5_a_change_is_all_or_none_even_when_a_write_fails(tmp_path, monkeypatch):
    folder = project(tmp_path / "store")
    history = tmp_path / "history"
    before = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    real, calls = pages.write, []

    def failing(base, path, text, library_file=False):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(base, path, text, library_file)
    monkeypatch.setattr(pages, "write", failing)
    with pytest.raises(retouch.RetouchError, match="couldn't be written"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "colour", "from": "#7a2a8f", "to": "#111111"},
                                                          {"op": "colour", "from": "#2a6f8f", "to": "#222222"}], history))
    monkeypatch.setattr(pages, "write", real)
    assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before
    assert not (history / "launch").exists()   # nothing to undo: nothing was changed
    # every file checked against pages' limits before any is written
    monkeypatch.setattr(pages, "FILE_MOST", len(INDEX) + 5)
    with pytest.raises(retouch.RetouchError, match="longer than"):
        run(retouch.change(tmp_path / "store", "launch", [{"op": "variable", "name": "tagline", "value": "x" * 40}], history))
    monkeypatch.setattr(pages, "FILE_MOST", 300_000)
    # one lock a project; a history entry taken by another writer is never written over
    assert retouch.lock_for(tmp_path / "store", "launch") is retouch.lock_for(tmp_path / "store", "launch")
    (history / "launch" / "1").mkdir(parents=True)
    run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Recieve", "to": "Receive"}], history))
    assert (history / "launch" / "2" / "change.json").is_file()


def test_6_words_never_reach_an_attribute_and_colours_only_values(tmp_path):
    folder = project(tmp_path / "store")
    pages.write(tmp_path / "store", "launch/compositions/two.html",
                scene("two", "Recieve it", "#2a6f8f").replace('class="clip t"', 'class="clip t" title="a > Recieve"'))
    run(retouch.change(tmp_path / "store", "launch", [{"op": "text", "find": "Recieve", "to": 'x" onmouseover="alert(1)'}],
                       tmp_path / "h"))
    two = (folder / "compositions" / "two.html").read_text()
    assert 'title="a > Recieve"' in two and "x&quot; onmouseover=&quot;alert(1) it" in two and 'onmouseover="' not in two
    pages.write(tmp_path / "store", "launch/compositions/three.html",
                scene("three", "Order &#2a6f8f; now", "#2a6f8f").replace("</style>", "#2a6f8f{opacity:1}</style>")
                .replace('<div id="root"', '<a href="#2a6f8f"></a><svg><rect fill="#2a6f8f"/></svg><div id="root"'))
    run(retouch.change(tmp_path / "store", "launch", [{"op": "colour", "from": "#2a6f8f", "to": "#123456", "file": "compositions/three.html"}],
                       tmp_path / "h"))
    three = (folder / "compositions" / "three.html").read_text()
    assert "background:#123456" in three and 'fill="#123456"' in three   # values
    assert "#2a6f8f{opacity:1}" in three and 'href="#2a6f8f"' in three and "&#2a6f8f;" in three   # never a selector, link or entity
