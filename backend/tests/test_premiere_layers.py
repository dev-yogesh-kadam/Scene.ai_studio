"""A film made as a page or a motion project, exported for Premiere in separate layers (layers.py, Task 10): its shots on
V1, a clean film on V2, its text and graphics see-through on V3, the finished film on top (off), the final mix on A1
and each sound on its own (off); the layers checked against the film; the version of a project that made a film kept
with it. Rendered here with HyperFrames (tiny films: 320x180, 2 s)."""

import io
import json
import shutil
import zipfile
from xml.etree import ElementTree as ET

import pytest

from scene import layers, motion, pages, premiere
from test_api import after, register
from test_film_api import item, made
from test_premiere import package, prepared

needs_hyperframes = pytest.mark.skipif(not motion.status()["ready"], reason="HyperFrames is not installed here")

PAGE = """<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{margin:0;width:320px;height:180px;overflow:hidden;background:#000}
.full{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
#t1{position:absolute;left:16px;top:24px;color:#ffffff;font-family:"Montserrat";font-size:26px;font-weight:700}
#t2{position:absolute;left:16px;top:110px;color:#ffd60a;font-size:20px}
__STYLE__</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="2" data-width="320" data-height="180">
 <video id="v1" class="clip full" src="a.mp4" data-start="0" data-duration="1" data-track-index="0" muted playsinline></video>
 <video id="v2" class="clip full" src="b.mp4" data-start="1" data-duration="1" data-media-start="0.5" data-playback-rate="1.5"
        data-track-index="0" muted playsinline></video>
 <div id="t1" class="clip" data-start="0.2" data-duration="1.2" data-track-index="2">Salt &lt; snow &amp; नमस्ते</div>
 <div id="t2" class="clip" data-start="1" data-duration="0.8" data-track-index="3">Second</div>
 <audio id="music" class="clip" src="music.mp3" data-start="0" data-duration="2" data-volume="0.5"></audio>
 <audio id="hit" class="clip" src="whoosh.mp3" data-start="1" data-duration="0.4"></audio>
</div>
<script>const tl = gsap.timeline({paused: true}); tl.from("#t1", {opacity: 0, duration: 0.2}, 0.2);
window.__timelines = window.__timelines || {}; window.__timelines["main"] = tl;</script></body></html>"""


def media_items(client, me):
    a = item(client, me, "Fox run", "video", "a.mp4", ["-f", "lavfi", "-i", "testsrc=d=2:s=320x180:r=30", "-pix_fmt", "yuv420p"])
    b = item(client, me, "Snow field", "video", "b.mp4", ["-f", "lavfi", "-i", "testsrc2=d=3:s=320x180:r=30", "-pix_fmt", "yuv420p"])
    music = item(client, me, "Score", "audio", "music.mp3", ["-f", "lavfi", "-i", "sine=f=220:d=2"])
    hit = item(client, me, "Whoosh", "audio", "whoosh.mp3", ["-f", "lavfi", "-i", "sine=f=880:d=0.4"])
    return a, b, music, hit


def page_film(client, me, style=""):
    a, b, music, hit = media_items(client, me)
    # a film is paid work (27 Dec): made in a project of the person's organization
    module = client.post("/api/projects", json={"name": "Layers"}).json()["id"]
    found = made(client, client.post("/api/edit/film", json={
        "op": "html", "project_id": module, "html": PAGE.replace("__STYLE__", style), "width": 320, "height": 180, "duration": 2, "fps": 30,
        "media": [{"name": "a.mp4", "item": a}, {"name": "b.mp4", "item": b}, {"name": "music.mp3", "item": music},
                  {"name": "whoosh.mp3", "item": hit}]}))
    return next(f for f in found if f["kind"] == "video")


def tracks(xml, kind):
    return xml.findall(f"./sequence/media/{kind}/track")


def times(track):
    return [[int(c.findtext(k)) for k in ("start", "end", "in")] for c in track.findall("clipitem")]


@needs_hyperframes
def test_a_page_film_comes_out_in_layers_with_its_tracks_times_and_names(client):
    me = register(client)
    film = page_film(client, me)
    plan = client.get(f"/api/library/{film['id']}/premiere").json()
    assert plan["layers"] and plan["summary"] == "2 shots, 2 titles, music, 1 sound effect", plan
    z, xml = package(client, film["id"])
    names = z.namelist()
    for name in ("Media/Clean film.mp4", "Media/Text and graphics.mov", "Media/Shot 01 - Fox run.mp4",
                 "Media/Shot 02 - Snow field.mp4", "Media/Finished film.mp4", "Media/Final mix.wav", "Media/Music - Score.wav",
                 "Media/Effect - Whoosh.wav", "Titles.srt", "Titles.csv", "Project/index.html", "README.txt"):
        assert name in names, (name, names)
    assert not any("conformed" in n or "shot_" in n for n in names)
    # 30 fps stays 30, as many frames as the film
    report = json.loads(z.read("Edit-report.json"))
    assert xml.findtext("./sequence/rate/timebase") == "30" and report["fps"] == 30 and report["frames"] == 60
    assert int(xml.findtext("./sequence/duration")) == 60
    video = tracks(xml, "video")
    assert [t.findtext("enabled") for t in video] == ["TRUE", "TRUE", "TRUE", "FALSE"]   # V1, V2, V3, finished film off
    v1, v2, v3, top = video
    assert times(v1)[0] == [0, 30, 0]                         # Fox run, uncut, at 0
    assert times(v1)[1][:2] == [30, 60] and times(v1)[1][2] == 0   # Snow field, trimmed and sped up: its own file
    assert [c.findtext("name") for c in v2.findall("clipitem")] == ["Clean film"] and times(v2) == [[0, 60, 0]]
    assert times(v3) == [[6, 54, 6]]                          # the two titles overlap in time: one clip
    assert v3.findtext("clipitem/alphatype") == "straight"
    assert top.findtext("clipitem/file/name") == "Finished film.mp4"
    audio = tracks(xml, "audio")
    assert [t.findtext("enabled") for t in audio][::2] == ["TRUE", "FALSE", "FALSE"]   # the mix on; music, then the effect, off
    assert [t.findtext("clipitem/name") for t in audio][::2] == ["Final mix", "Music - Score", "Effect - Whoosh"]
    assert times(audio[4]) == [[30, 42, 0]]                   # the effect at its time
    # the words of the titles, as words; the layers matched the film
    srt = z.read("Titles.srt").decode()
    assert "Salt < snow & नमस्ते" in srt and "00:00:00,200 --> 00:00:01,400" in srt
    assert "Montserrat" in z.read("Titles.csv").decode() and "#ffffff" in z.read("Titles.csv").decode()
    assert report["check"]["lowest"] >= layers.PASS and report["check"]["not_separated"] == []
    readme = z.read("README.txt").decode()
    assert "File > Import and pick Sequence.xml" in readme and ".prproj" not in readme
    assert "Text on V3 is a see-through video" in readme
    # exported again: the layers made last time are used
    kept = client.app.state.jobs.tmp_dir / "premiere-layers" / str(me["id"])
    assert len([p for p in kept.iterdir() if (p / "done.json").is_file()]) == 1
    z2, _ = package(client, film["id"])
    assert len(z2.namelist()) == len(names)


@needs_hyperframes
def test_a_blend_that_depends_on_the_picture_falls_back_and_says_so(client):
    me = register(client)
    film = page_film(client, me, "#t1{mix-blend-mode:difference;background:#ffffff}")
    z, xml = package(client, film["id"])
    report = json.loads(z.read("Edit-report.json"))
    assert report["check"]["not_separated"], report["check"]
    v2 = tracks(xml, "video")[1]
    assert "Finished film (not separated here)" in [c.findtext("name") for c in v2.findall("clipitem")]
    assert any("depend on the picture behind them" in n for n in report["notes"])
    assert "00:00:00" in z.read("README.txt").decode()


@needs_hyperframes
def test_a_quick_export_is_one_clip_at_the_film_rate(client):
    me = register(client)
    film = page_film(client, me)
    z, xml = package(client, film["id"], mode="quick")
    assert xml.findtext("./sequence/rate/timebase") == "30"
    assert [c.findtext("name") for c in xml.findall("./sequence/media/video/track/clipitem")] == [film["name"]]
    assert "Media/Clean film.mp4" not in z.namelist()


INDEX = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{margin:0;width:320px;height:180px;overflow:hidden;background:#000}
.full{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="2" data-width="320" data-height="180">
  <video id="shot" class="clip full" src="assets/a.mp4" data-start="0" data-duration="2" data-track-index="0" muted playsinline></video>
  <div id="one" data-composition-id="one" data-composition-src="compositions/one.html" data-start="0" data-duration="2"
       data-track-index="1" data-width="320" data-height="180" data-track-kind="graphics"></div>
</div>
<script>window.__timelines = window.__timelines || {}; window.__timelines["main"] = gsap.timeline({ paused: true });</script>
</body></html>"""
SCENE = """<template>
  <style>#root{position:absolute;inset:0}#one-t{position:absolute;left:20px;top:60px;font-weight:800;font-size:30px;color:#fff}</style>
  <div id="root" data-composition-id="one" data-width="320" data-height="180">
    <div id="one-t" class="clip" data-start="0.3" data-duration="1.4">__WORDS__</div>
  </div>
  <script>const tl = gsap.timeline({ paused: true }); window.__timelines["one"] = tl;</script>
</template>"""


def project_film(client, me, tmp_path):
    """A motion project with a nested scene, rendered as its job does, with the version that made it kept."""
    a = item(client, me, "Fox run", "video", "a.mp4", ["-f", "lavfi", "-i", "testsrc=d=2:s=320x180:r=30", "-pix_fmt", "yuv420p"])
    base = tmp_path / "pages"
    pages.write(base, "demo/index.html", INDEX)
    pages.write(base, "demo/compositions/one.html", SCENE.replace("__WORDS__", "Nested title"))
    source = base / "demo"
    folder = client.app.state.outputs.folder(me["id"])
    import asyncio
    made_film = asyncio.run(motion.render_project(source, folder / "film.mp4", 30, "mp4", {"a.mp4": folder / "a.mp4"}, review=False))
    settings = {"project_dir": str(source), "project": "demo", "fps": 30, "format": "mp4", "media": [{"name": "a.mp4", "item": a}]}
    film = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'edit/html', 'video', 'Demo film', ?, ?, '{}', 1)", (me["id"], made_film["files"][0].name, json.dumps(settings)))
    layers.keep_rendered(folder, film, source)
    return film, source, folder


@needs_hyperframes
def test_a_project_film_uses_the_version_that_made_it_and_an_older_changed_one_says_so(client, tmp_path):
    me = register(client)
    film, source, folder = project_film(client, me, tmp_path)
    assert (layers.rendered_dir(folder, film) / "compositions" / "one.html").is_file()
    # the project changed after the render: the kept version is used, and it matches
    pages.write(tmp_path / "pages", "demo/compositions/one.html", SCENE.replace("__WORDS__", "Changed words, much longer now"))
    z, xml = package(client, film)
    assert "Nested title" in z.read("Titles.srt").decode()
    assert "Project/compositions/one.html" in z.namelist() and not any(n.startswith("Project/lib/") for n in z.namelist())
    assert json.loads(z.read("Edit-report.json"))["check"]["not_separated"] == []
    # an older film (no kept version) whose page changed: one clip, said so
    shutil.rmtree(layers.rendered_dir(folder, film))
    pages.write(tmp_path / "pages", "demo/index.html", INDEX.replace("assets/a.mp4", "assets/a.mp4\" style=\"filter:invert(1)"))
    z, xml = package(client, film)
    report = json.loads(z.read("Edit-report.json"))
    assert report["layers"] is False and any("changed after this film was made" in n for n in report["notes"])
    # deleting the film deletes the version kept with it
    layers.keep_rendered(folder, film, source)
    assert client.delete(f"/api/library/{film}").status_code == 200
    assert not layers.rendered_dir(folder, film).exists()


@needs_hyperframes
def test_a_cancelled_export_leaves_nothing_and_a_full_disk_is_said(client, monkeypatch):
    me = register(client)
    film = page_film(client, me)
    started = client.post(f"/api/library/{film['id']}/premiere", json={"mode": "layers"}).json()["job"]
    import time
    reached = 0
    for _ in range(400):   # cancelled while it renders
        reached = client.get(f"/api/premiere/job/{started}").json()["step"]
        if reached >= 2:
            break
        time.sleep(0.05)
    assert reached >= 2   # it was rendering the clean film
    assert client.delete(f"/api/jobs/{started}").status_code == 200
    assert after(client, started)["status"] == "cancelled"
    assert not client.app.state.jobs.premiere
    tmp = client.app.state.jobs.tmp_dir
    assert not list(tmp.glob("scene-premiere-*")) and not list(tmp.rglob("layers-*"))   # nothing left behind
    # not enough room for the see-through layer: said before it is rendered
    monkeypatch.setattr(premiere, "free_bytes", lambda directory: 10 * 1024 ** 2)
    done = prepared(client, film["id"])
    assert done["status"] == "failed" and ("free disk space" in done["error"] or "storage" in done["error"]), done


def test_an_export_is_the_owners_only_and_one_at_a_time(client):
    me = register(client)
    clip = item(client, me, "Clip", "video", "one.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=96x64:r=24:d=3", "-pix_fmt", "yuv420p"])
    first = client.post(f"/api/library/{clip}/premiere", json={"mode": "quick"})
    assert first.status_code == 200
    job = after(client, first.json()["job"])
    assert client.get("/api/premiere/job/" + job["id"]).json()["status"] == "done"
    assert client.post(f"/api/library/{clip}/premiere", json={"mode": "sideways"}).status_code == 400
    client.cookies.clear()
    register(client, email="someone-else@example.com")
    assert client.get(f"/api/premiere/job/{job['id']}").status_code == 404
    assert client.get(f"/api/library/{clip}/premiere").status_code == 404
    assert client.post(f"/api/library/{clip}/premiere", json={}).status_code == 404


def test_two_exports_at_once_are_refused_while_one_waits(client):
    me = register(client)
    clip = item(client, me, "Clip", "video", "one.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=96x64:r=24:d=3", "-pix_fmt", "yuv420p"])
    client.app.state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, summary, status, est_seconds, cost, "
                            "created) VALUES ('waitingexport', ?, 'x', ?, 'edit', '{}', '', 'running', 1, 0, 1)",
                            (me["id"], premiere.WORKFLOW))
    refused = client.post(f"/api/library/{clip}/premiere", json={"mode": "quick"})
    assert refused.status_code == 429 and "already being prepared" in refused.text


def test_a_flat_clip_keeps_its_own_rate_and_is_not_encoded_again(client):
    me = register(client)
    clip = item(client, me, "Clip", "video", "one.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=96x64:r=30:d=2", "-pix_fmt", "yuv420p"])
    plan = client.get(f"/api/library/{clip}/premiere").json()
    assert plan["layers"] is False and "one flat video" in plan["notes"][0]
    z, xml = package(client, clip)
    assert xml.findtext("./sequence/rate/timebase") == "30" and int(xml.findtext("./sequence/duration")) == 60
    assert not any("fitted" in n for n in z.namelist())
    assert "This is one flat video" in z.read("README.txt").decode()


def test_names_windows_keeps_for_devices_get_a_word_after_them():
    assert premiere.media_name("CON") == "CON clip" and premiere.media_name("nul.txt") == "nul.txt clip"
    assert premiere.media_name("Com1") == "Com1 clip" and premiere.media_name("Console") == "Console"
    assert premiere.media_name("Fox: run / 2") == "Fox run 2"


def test_a_film_whose_shot_is_gone_still_comes_out_as_one_clip(client):
    me = register(client)
    shot = item(client, me, "Fox run", "video", "a.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=96x64:r=30:d=2", "-pix_fmt", "yuv420p"])
    film = item(client, me, "Film", "video", "film.mp4", ["-f", "lavfi", "-i", "color=c=red:s=96x64:r=30:d=2", "-pix_fmt", "yuv420p"])
    settings = {"html": "<html></html>", "width": 96, "height": 64, "duration": 2, "fps": 30, "format": "mp4",
                "media": [{"name": "a.mp4", "item": shot}]}
    client.app.state.db.run("UPDATE generations SET workflow = 'edit/html', settings = ? WHERE id = ?", (json.dumps(settings), film))
    client.app.state.db.run("DELETE FROM generations WHERE id = ?", (shot,))
    plan = client.get(f"/api/library/{film}/premiere").json()
    assert plan["layers"] is False and "no longer in your library" in plan["notes"][0]
    z, xml = package(client, film, mode="quick")   # Quick still works
    assert [c.findtext("name") for c in xml.findall("./sequence/media/video/track/clipitem")] == ["Film"]


SCENES_INDEX = """<!doctype html>
<html><head><meta charset="UTF-8"><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{margin:0;width:320px;height:180px;overflow:hidden;background:#000}</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="4" data-width="320" data-height="180">
 <div id="s1" data-composition-id="one" data-composition-src="compositions/one.html" data-start="0" data-duration="2"
      data-track-index="0" data-width="320" data-height="180"></div>
 <div id="s2" class="clip" data-start="2" data-duration="2" data-track-index="0" style="position:absolute;inset:0;background:#123">
   <img id="photo" class="clip" src="assets/p.png" data-start="2" data-duration="2" style="position:absolute;inset:0;width:100%;height:100%">
   <div id="t2" class="clip" data-start="2.2" data-duration="1.5" style="position:absolute;left:10px;top:10px;color:#fff;font-size:24px">Second title</div>
 </div>
</div>
<script>window.__timelines = window.__timelines || {}; window.__timelines["main"] = gsap.timeline({ paused: true });</script>
</body></html>"""
SCENES_ONE = """<template><div id="root" data-composition-id="one" data-width="320" data-height="180">
 <video id="shot1" class="clip" src="assets/a.mp4" data-start="0" data-duration="2" muted playsinline
        style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover"></video>
 <div id="t1" class="clip" data-start="0.3" data-duration="1.4" style="position:absolute;left:10px;top:60px;color:#fff;font-size:24px">First title</div>
</div><script>window.__timelines["one"] = gsap.timeline({ paused: true });</script></template>"""


def mean_at(path, seconds):
    """The mean brightness of a frame (0-255)."""
    import asyncio
    import tempfile
    from PIL import Image, ImageStat
    from scene import media
    with tempfile.TemporaryDirectory() as tmp:
        still = f"{tmp}/f.png"
        asyncio.run(media._ffmpeg("-loglevel", "error", "-ss", f"{seconds}", "-i", path, "-frames:v", "1", still))
        return sum(ImageStat.Stat(Image.open(still).convert("RGB")).mean) / 3


@needs_hyperframes
def test_scenes_holding_shots_and_titles_keep_their_shots_in_the_clean_film(client, tmp_path):
    me = register(client)
    folder = client.app.state.outputs.folder(me["id"])
    a = item(client, me, "Fox run", "video", "a.mp4", ["-f", "lavfi", "-i", "testsrc=d=2:s=320x180:r=30", "-pix_fmt", "yuv420p"])
    p = item(client, me, "Red photo", "image", "p.png", ["-f", "lavfi", "-i", "color=c=red:s=320x180", "-frames:v", "1"])
    base = tmp_path / "pages"
    pages.write(base, "scenes/index.html", SCENES_INDEX)
    pages.write(base, "scenes/compositions/one.html", SCENES_ONE)
    source = base / "scenes"
    import asyncio
    files = {"a.mp4": folder / "a.mp4", "p.png": folder / "p.png"}
    made_film = asyncio.run(motion.render_project(source, folder / "scenes.mp4", 30, "mp4", files, review=False))
    settings = {"project_dir": str(source), "project": "scenes", "fps": 30, "format": "mp4",
                "media": [{"name": "a.mp4", "item": a}, {"name": "p.png", "item": p}]}
    film = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'edit/html', 'video', 'Scenes film', ?, ?, '{}', 1)", (me["id"], made_film["files"][0].name, json.dumps(settings)))
    layers.keep_rendered(folder, film, source)
    plan = client.get(f"/api/library/{film}/premiere").json()
    assert plan["summary"] == "1 shot, 2 titles", plan   # the scenes and the photo are not titles
    z, xml = package(client, film)
    report = json.loads(z.read("Edit-report.json"))
    assert report["check"]["not_separated"] == [] and report["check"]["lowest"] >= layers.PASS, report["check"]
    assert not any("depend on the picture" in n or "changed" in n for n in report["notes"])
    srt = z.read("Titles.srt").decode()
    assert "First title" in srt and "Second title" in srt and srt.count("-->") == 2
    v3 = tracks(xml, "video")[2]
    assert times(v3) == [[9, 51, 9], [66, 111, 66]]       # the two titles, not the scenes around them
    extracted = tmp_path / "zip"
    z.extractall(extracted)
    clean = extracted / "Media" / "Clean film.mp4"
    assert mean_at(clean, 1.0) > 40                         # the shot inside the scene is in the clean film
    assert mean_at(clean, 3.0) > 40                         # and the full-frame photo
    graphics = extracted / "Media" / "Text and graphics.mov"
    assert mean_at(graphics, 1.0) < mean_at(clean, 1.0)     # the text layer holds only the words


@needs_hyperframes
def test_a_title_laid_over_a_video_in_the_plain_style_comes_apart_too(client):
    me = register(client)
    clip = item(client, me, "Harbour", "video", "harbour.mp4", ["-f", "lavfi", "-i", "testsrc=d=3:s=320x180:r=24", "-pix_fmt", "yuv420p"])
    folder = client.app.state.outputs.folder(me["id"])
    import asyncio
    values = {"title": "Mira Laurent", "subtitle": "Harbour pilot"}
    asyncio.run(motion.render("lower_third", dict(values), folder / "lower.mp4", folder / "harbour.mp4"))
    settings = {"template": "lower_third", "values": values, "parent": clip}
    film = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'edit/motion', 'video', 'Lower third', 'lower.mp4', ?, '{}', 1)", (me["id"], json.dumps(settings)))
    assert client.get(f"/api/library/{film}/premiere").json()["summary"] == "1 shot, 1 title"
    z, xml = package(client, film)
    assert {"Media/Clean film.mp4", "Media/Text and graphics.mov", "Media/Shot 01 - Harbour.mp4"} <= set(z.namelist())
    assert "Mira Laurent" in z.read("Titles.srt").decode()
    assert json.loads(z.read("Edit-report.json"))["check"]["lowest"] >= layers.PASS
    # its video gone: one clip, said so
    client.app.state.db.run("DELETE FROM generations WHERE id = ?", (clip,))
    z, xml = package(client, film)
    report = json.loads(z.read("Edit-report.json"))
    assert report["layers"] is False and any("no longer in your library" in n for n in report["notes"])
