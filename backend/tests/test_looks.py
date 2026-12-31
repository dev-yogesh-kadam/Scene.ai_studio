"""Video looks (Task 21 Part 4): grades and effects (HyperFrames' data-color-grading and <hf-color-group>), grades compared
in one picture, speed ramps on the rate lane, motion blur's capture tier refused, a face, plate or email hidden between
two times, a person cut out (u2net_human_seg in .venv-matte) with progress and cancel, the Premiere export's notes, local
fonts with no font site left, and no word about credits from the agent. The Done-when ("make this warmer and put the
title behind her" in one message) is driven by a fake agent on a 2 s clip of a person: tests/fixtures/person_epps_nasa.mp4,
NASA astronaut Jeanette Epps, 4 Oct 2019 (images.nasa.gov, iss061m2627771232; a work of NASA, public domain)."""

import asyncio
import json
import re
import shutil
import time
from pathlib import Path

import pytest
from PIL import Image, ImageStat

from scene import agent, fonts, layers, library, looks, matte, media, motion, sound
from test_api import after, register
from test_film_api import item as library_item

PERSON = Path(__file__).parent / "fixtures" / "person_epps_nasa.mp4"
fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.LOCK_FILE.is_file()
needs_hyperframes = pytest.mark.skipif(not (motion.status()["ready"] and fetched), reason="HyperFrames is not installed here")
needs_matte = pytest.mark.skipif(not matte.ready(), reason="the background remover is not installed (scripts/install_matte.py)")
needs_fonts = pytest.mark.skipif(not fonts.here(), reason="the local fonts are not fetched (fetch_motion_library.py --only fonts)")
LUT_2 = ("TITLE \"identity\"\n# a 2-point cube\nLUT_3D_SIZE 2\n" + "".join("{} {} {}\n".format(r, g, b) for b in (0, 1) for g in (0, 1)
                                                                           for r in (0, 1))).encode("ascii")


def run(coro):
    return asyncio.run(coro)


def dist_text(marker):
    """The text of HyperFrames' dist file that holds `marker` (its chunks are named by hashes)."""
    for path in sorted((motion.MOTION_DIR / "node_modules" / "hyperframes" / "dist").glob("chunk-*.js")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if marker in text:
            return text
    pytest.skip("HyperFrames' dist is not here")


# ---------------------------------------------------------------- the grading contract, as HyperFrames reads it

def test_the_grading_contract_is_the_installed_hyperframes_one():
    text = dist_text("var COLOR_GRADING_EFFECT_KEYS = [")
    for name, ours in (("COLOR_GRADING_TOP_LEVEL_KEYS", looks.TOP_KEYS), ("COLOR_GRADING_ADJUST_KEYS", looks.ADJUST_KEYS),
                       ("COLOR_GRADING_DETAIL_KEYS", looks.DETAIL_KEYS), ("COLOR_GRADING_EFFECT_KEYS", looks.EFFECT_KEYS)):
        found = re.search(r"var {} = \[(.*?)\];".format(name), text, re.DOTALL).group(1)
        assert tuple(re.findall(r'"([\w]+)"', found)) == ours, name
    presets = re.findall(r'^\s*preset\("([\w-]+)"', dist_text('preset("home-movie-8mm"'), re.MULTILINE)
    assert tuple(dict.fromkeys(presets)) == looks.PRESETS and len(looks.PRESETS) == 18
    assert len(set(looks.EFFECTS.values())) == 18 and set(looks.EFFECTS.values()) <= set(looks.EFFECT_KEYS)


def test_a_grade_is_read_as_hyperframes_reads_it():
    assert looks.grading_problems({"preset": "warm-daylight", "intensity": 0.8, "adjust": {"temperature": 0.3, "exposure": 1.5},
                                   "details": {"vignette": 0.2}, "effects": {"bloom": 2, "ascii": 1},
                                   "wheels": {"shadows": {"hue": 200, "amount": 0.3}}, "curves": {"master": [[0, 0.05], [1, 0.95]]},
                                   "palette": ["#112233", "#ffeedd"]}) == []
    said = " ".join(looks.grading_problems({"preset": "sepia-dream", "adjust": {"warmth": 1, "contrast": 3}, "effects": {"bloom": 4},
                                            "curves": {"master": [[0, 2]]}, "palette": ["red"], "colorSpace": "p3", "extra": 1}))
    for words in ("sepia-dream", "warmth", "adjust.contrast", "effects.bloom", "curves.master", "palette", "colorSpace", "extra"):
        assert words in said, words
    assert looks.grading_problems({"preset": "$look", "intensity": "${strength}"}) == []   # project variables


@pytest.mark.parametrize("src", ["https://example.com/a.cube", "//example.com/a.cube", "../a.cube", "assets/../a.cube", "C:/a.cube",
                                 "file:///C:/a.cube", "\\\\host\\a.cube", "a.png", "assets/sub/a.cube", "data:text/plain,LUT"])
def test_a_lut_is_only_a_file_given_never_a_link_or_a_path(src):
    assert looks.grading_problems({"lut": {"src": src}}, luts={"a.cube"})
    assert looks.grading_problems({"lut": src}, luts={"a.cube"})


def test_a_lut_must_be_one_of_the_files_given():
    assert looks.grading_problems({"lut": {"src": "assets/look.cube", "intensity": 0.7}}, luts={"look.cube"}) == []
    assert "isn't one of the files given" in looks.grading_problems({"lut": "other.cube"}, luts={"look.cube"})[0]


PAGE = """<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="1" data-width="320" data-height="180"__ROOT__>
<video id="v" class="clip" src="clip.mp4" data-start="0" data-duration="1" muted __V__></video>__MORE__</div>
<script>window.__timelines = window.__timelines || {}; window.__timelines["main"] = gsap.timeline({paused: true});</script></body></html>"""


def page(v="", more="", root=""):
    return PAGE.replace("__V__", v).replace("__MORE__", more).replace("__ROOT__", root)


def test_a_page_with_a_look_is_checked_before_the_render():
    good = page("data-color-group=\"g\"", "<hf-color-group id=\"g\" data-color-grading='{\"preset\":\"vhs-playback\"}'></hf-color-group>",
                ' data-motion-blur="on"')
    motion.check_page(good, 320, 180, 1, {"clip.mp4"})
    motion.check_page(page("data-color-grading='{&quot;adjust&quot;:{&quot;temperature&quot;:0.3}}'"), 320, 180, 1, {"clip.mp4"})

    def no(html, words, names=("clip.mp4",)):
        with pytest.raises(motion.MotionError) as caught:
            motion.check_page(html, 320, 180, 1, set(names))
        assert words in str(caught.value), str(caught.value)

    no(page("data-color-grading='{not json'"), "not valid JSON")
    no(page("data-color-grading='{\"preset\":\"nope\"}'"), "isn't one of HyperFrames'")
    no(page("data-color-group=\"look\""), "no <hf-color-group>")
    no(page("", "<hf-color-group data-color-grading='{\"preset\":\"neutral\"}'></hf-color-group>"), "needs an id")
    no(page("", "", ' data-motion-blur="on" data-motion-blur-tier="capture"'), "freezes graded clips")
    no(page("data-playback-rate=\"12\""), "0.1 to 10")
    no(page("data-color-grading='{\"lut\":\"https://example.com/x.cube\"}'"), "never a link or a path")
    no(page("data-color-grading='{\"lut\":\"x.cube\"}'"), "isn't one of the files given")
    motion.check_page(page("data-color-grading='{\"lut\":\"x.cube\"}'"), 320, 180, 1, {"clip.mp4", "x.cube"})


def test_a_project_with_a_look_is_checked_before_the_render(tmp_path):
    project = tmp_path / "p"
    (project / "assets").mkdir(parents=True)
    (project / "assets" / "clip.mp4").write_bytes(b"x")
    (project / "index.html").write_text(page("data-color-grading='{\"lut\":{\"src\":\"assets/look.cube\"}}'").replace(
        'src="clip.mp4"', 'src="assets/clip.mp4"'), encoding="utf-8")
    motion._stage(project, {})   # as a render stages it: GSAP from the copy here
    with pytest.raises(motion.MotionError, match="isn't one of the files given"):
        motion.check_project(project, approved=set())
    (project / "assets" / "look.cube").write_text("LUT_3D_SIZE 2\n" + "0 0 0\n" * 8, encoding="utf-8")
    assert motion.check_project(project, approved=set()) == (320, 180, 1.0)


# ---------------------------------------------------------------- speed, hiding: the arithmetic

def test_a_speed_lane_plays_the_part_of_the_clip_to_its_end():
    lane, seconds = looks.speed_lane(6.0, rate=2)
    assert lane == [(0.0, 2.0)] and seconds == pytest.approx(3.0)
    for preset in looks.SPEED_PRESETS:
        lane, seconds = looks.speed_lane(6.0, preset=preset)
        assert looks.source_time(lane, seconds) == pytest.approx(6.0, abs=0.02), preset
    lane, seconds = looks.speed_lane(6.0, points=[(0, 1), (2, 0.25), (4, 2)])
    assert looks.source_time(lane, seconds) == pytest.approx(6.0, abs=0.01) and seconds == pytest.approx(5.617, abs=0.01)
    assert looks.rate_at([(0, 1), (2, 0.25)], 1) == pytest.approx(0.5)   # geometric between points, as HyperFrames samples


def test_faces_are_held_over_a_missed_look_and_two_faces_stay_apart():
    sizes = [(640, 360)] * 4
    face, other = [100, 100, 60, 60, 0.9, "face"], [500, 80, 40, 40, 0.8, "face"]
    found = [[face, other], [face], [], [[110, 100, 60, 60, 0.9, "face"]]]
    windows = looks.face_windows([0.1, 0.3, 0.5, 0.7], found, sizes, 0.0, 0.8)
    assert windows[0][0] == 0.0 and windows[-1][1] == 0.8                     # the whole span is covered
    at_miss = [w for w in windows if w[0] <= 0.55 < w[1]]
    assert at_miss, "a look that missed the face still covers it (held from the looks around it)"
    assert all(w[2][2] < 0.5 for w in windows), "a face is never joined to another face across the frame"
    biggest = looks.face_windows([0.1], [[other, face]], [(640, 360)], 0.0, 0.2, largest=True)
    assert len(biggest) == 1 and biggest[0][2][0] < 0.2                        # only the bigger face


def test_a_box_moves_in_a_line_and_the_graph_draws_only_inside_it():
    windows = looks.box_windows([0.1, 0.1, 0.2, 0.1], [0.5, 0.1, 0.2, 0.1], 1.0, 2.0)
    assert windows[0][0] == 1.0 and windows[-1][1] == 2.0 and len(windows) == 5
    assert windows[0][2][0] == pytest.approx(0.1) and windows[-1][2][0] + windows[-1][2][2] == pytest.approx(0.7)
    graph = looks.hide_graph(windows, 320, 180, "pixelate")
    assert graph.count("drawbox=x=") == 5 + 1 and "between(t\\,1.000\\,1.200)" in graph and "neighbor" in graph
    for style, word in (("blur", "gblur"), ("black", "c=black:t=fill")):
        assert word in looks.hide_graph(windows, 320, 180, style)
    with pytest.raises(looks.LookError):
        looks._box([0.9, 0.1, 0.2], "box")


# ---------------------------------------------------------------- the film tool's ops: checked before anything is queued

def test_looks_are_checked_before_anything_is_queued(client, monkeypatch):
    me = register(client)
    clip = library_item(client, me, "Clip", "video", "clip.mp4", ["-f", "lavfi", "-i", "color=c=0x334455:s=320x180:r=25:d=2",
                                                                  "-pix_fmt", "yuv420p"])
    picture = library_item(client, me, "Still", "image", "still.png", ["-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1"])
    folder = client.app.state.outputs.folder(me["id"])
    # a LUT comes in through the upload route (a .cube is a text upload, checked as a LUT there); its file then
    # spoiled on disk, so the check when the grade is queued is the one that refuses it
    uploaded = client.post("/api/library/upload", files={"file": ("look.cube", LUT_2, "text/plain")})
    assert uploaded.status_code == 200 and uploaded.json()["kind"] == "text", uploaded.text
    bad_lut = uploaded.json()["id"]
    (folder / uploaded.json()["filename"]).write_text("not a lut", encoding="utf-8")
    jobs = len(client.app.state.db.all("SELECT id FROM jobs"))
    post = lambda **body: client.post("/api/edit/film", json=body)
    for body, words in (
            ({"op": "grade", "video": clip}, "A grade is an object"),
            ({"op": "grade", "video": clip, "grade": {"preset": "nope"}}, "isn't one of HyperFrames'"),
            ({"op": "grade", "video": clip, "image": picture, "grade": {"preset": "neutral"}}, "one \"video\" or one \"image\""),
            ({"op": "grade", "video": clip, "compare": [{"label": "a", "grade": {"preset": "neutral"}}]}, "2 to 4"),
            ({"op": "grade", "video": clip, "grade": {"lut": "https://example.com/x.cube"}}, "never a link"),
            ({"op": "grade", "video": clip, "grade": {"preset": "neutral"}, "lut": bad_lut}, "3D LUT"),
            ({"op": "grade", "image": picture, "grade": {"preset": "neutral"}, "videos": [clip]}, "goes with a video"),
            ({"op": "speed", "video": clip}, "one way"),
            ({"op": "speed", "video": clip, "rate": 20}, "rate must be"),
            ({"op": "speed", "video": clip, "preset": "warp"}, "preset is one of"),
            ({"op": "speed", "video": clip, "points": [{"at": 0, "rate": 1}]}, "points are 2 to"),
            ({"op": "hide", "video": clip, "from": 0, "to": 1, "what": "eyes"}, "what is"),
            ({"op": "hide", "video": clip, "from": 0, "to": 1, "what": "box", "box": [0.5, 0.5, 2, 0.1]}, "shares of the frame"),
            ({"op": "hide", "video": clip, "from": 0, "to": 1, "style": "emoji"}, "style is one of"),
            ({"op": "hide", "video": clip, "from": 2, "to": 1}, "ends before it starts"),
            # compare is one picture to choose from: a grade or more clips with it are refused, not ignored
            ({"op": "grade", "video": clip, "grade": {"preset": "neutral"}, "compare": [
                {"label": "a", "grade": {"preset": "neutral"}}, {"label": "b", "grade": {"preset": "mono-clean"}}]}, "takes no \"grade\""),
            ({"op": "grade", "video": clip, "videos": [clip], "compare": [
                {"label": "a", "grade": {"preset": "neutral"}}, {"label": "b", "grade": {"preset": "mono-clean"}}]}, "takes no \"videos\""),
            # faces are looked for at least once a second: a span past 300 s is refused when it is queued
            ({"op": "hide", "video": clip, "from": 0, "to": 301, "what": "faces"}, "at most 300 s"),
            ({"op": "grade", "video": clip, "grade": {"secondaries": [{"key": {"hue": {"center": 400}}, "correction": {}}]}},
             "secondaries[0].key.hue.center")):
        response = post(**body)
        assert response.status_code == 400 and words in response.json()["detail"], (body, response.text)
    monkeypatch.setattr(matte, "ready", lambda: False)
    response = post(op="cutout", video=clip)
    assert response.status_code == 400 and "install_matte" in response.json()["detail"]
    register(client, email="other@example.com")            # someone else may not use them
    for body in ({"op": "grade", "video": clip, "grade": {"preset": "neutral"}}, {"op": "speed", "video": clip, "rate": 2},
                 {"op": "hide", "video": clip, "from": 0, "to": 1}, {"op": "cutout", "video": clip}):
        assert post(**body).status_code == 404, body
    assert len(client.app.state.db.all("SELECT id FROM jobs")) == jobs   # nothing was queued


# ---------------------------------------------------------------- renders (HyperFrames on this machine)

def _mean(path, box=None):
    with Image.open(path) as im:
        return ImageStat.Stat(im.convert("RGB").crop(box) if box else im.convert("RGB")).mean


@needs_hyperframes
def test_a_grade_warms_a_clip_and_its_own_sound_is_copied_untouched(tmp_path):
    made = run(looks.grade(PERSON, "video", tmp_path / "warm.mp4", {"adjust": {"temperature": 0.5, "tint": 0.05}}, work_dir=tmp_path / "w"))
    found = run(media.probe(tmp_path / "warm.mp4"))
    assert found["audio"] and found["seconds"] == pytest.approx(2, abs=0.15) and (made["width"], made["height"]) == (320, 180)
    run(media.frame_at(PERSON, 1.0, tmp_path / "a.png"))
    run(media.frame_at(tmp_path / "warm.mp4", 1.0, tmp_path / "b.png"))
    before, after_ = _mean(tmp_path / "a.png"), _mean(tmp_path / "b.png")
    assert after_[0] - after_[2] > before[0] - before[2] + 4   # redder against blue: warmer
    original = run(media._ffmpeg("-i", PERSON, "-map", "0:a", "-c", "copy", "-f", "null", "-", check=False))
    assert "aac" in original


@needs_hyperframes
def test_grades_are_compared_as_one_labelled_picture(tmp_path):
    made = run(looks.compare(PERSON, "video", tmp_path / "x.mp4", [{"label": "Warm", "grade": {"preset": "warm-daylight"}},
                                                                     {"label": "<b>Mono</b>", "grade": {"preset": "mono-clean"}},
                                                                     {"label": "VHS", "grade": {"preset": "vhs-playback"}}],
                               work_dir=tmp_path / "w"))
    sheet = made["files"][0]
    assert sheet.name.endswith("_compare.png") and made["cells"] == ["original", "Warm", "<b>Mono</b>", "VHS"]
    with Image.open(sheet) as im:
        assert im.size == (made["width"], made["height"]) == looks.compare_metrics(4, 320, 180)[3:]
    columns, _, cell_h, _, _ = looks.compare_metrics(4, 320, 180)
    pad, lab = looks.PADDING, looks.LABEL_HEIGHT
    mono = (pad, pad * 2 + cell_h + lab + lab, pad + 200, pad * 2 + cell_h * 2 + lab)   # the third cell: second row, first column
    r, g, b = _mean(sheet, mono)
    assert abs(r - g) < 4 and abs(g - b) < 4   # black and white is grey
    with pytest.raises(looks.LookError, match="2 to 4"):
        run(looks.compare(PERSON, "video", tmp_path / "y.mp4", [{"label": "one", "grade": {"preset": "neutral"}}]))


@needs_hyperframes
def test_a_speed_ramp_plays_the_clip_to_its_end_with_its_sound(tmp_path):
    made = run(looks.speed(PERSON, tmp_path / "slow.mp4", preset="slowmo-middle", work_dir=tmp_path / "w"))
    lane, seconds = looks.speed_lane(2.0, preset="slowmo-middle")
    assert made["seconds"] == pytest.approx(seconds, abs=0.1) and made["seconds"] > 2.6
    assert run(media.probe(tmp_path / "slow.mp4"))["audio"]


def test_hide_covers_the_box_and_leaves_the_rest(tmp_path):
    made = run(looks.hide(PERSON, tmp_path / "hid.mp4", 0.5, 1.5, "box", box=[0.1, 0.1, 0.3, 0.3], style="black", work_dir=tmp_path / "w"))
    assert [Path(f).name for f in made["files"]] == ["hid.mp4", "hid_check_first.jpg", "hid_check_middle.jpg", "hid_check_last.jpg"]
    run(media.frame_at(tmp_path / "hid.mp4", 1.0, tmp_path / "in.png"))
    run(media.frame_at(PERSON, 1.0, tmp_path / "orig.png"))
    assert max(_mean(tmp_path / "in.png", (40, 25, 120, 65))) < 20                          # black inside the box
    outside = (200, 100, 300, 170)
    assert all(abs(a - b) < 3 for a, b in zip(_mean(tmp_path / "in.png", outside), _mean(tmp_path / "orig.png", outside)))
    run(media.frame_at(tmp_path / "hid.mp4", 0.2, tmp_path / "before.png"))                  # not before the span
    assert max(_mean(tmp_path / "before.png", (40, 25, 120, 65))) > 30


def test_hide_finds_her_face_and_says_a_moving_subject_needs_a_look(tmp_path):
    from scene import faces
    if not faces.ready():
        pytest.skip("the face finder is not installed")
    made = run(looks.hide(PERSON, tmp_path / "face.mp4", 0.0, 2.0, "face", style="blur", work_dir=tmp_path / "w"))
    facts = made["each"][0]
    assert facts["looks_with_a_face"] >= facts["looks"] - 1 and "careful look" in made["note"]
    run(media.frame_at(tmp_path / "face.mp4", 1.0, tmp_path / "f.png"))
    run(media.frame_at(PERSON, 1.0, tmp_path / "o.png"))
    with Image.open(tmp_path / "f.png") as a, Image.open(tmp_path / "o.png") as b:
        face = (140, 15, 185, 75)   # her face in the 320x180 fixture
        sharp = lambda im: ImageStat.Stat(im.convert("L").crop(face).filter(__import__("PIL.ImageFilter").ImageFilter.FIND_EDGES)).mean[0]
        assert sharp(a) < sharp(b) * 0.6   # blurred


@needs_hyperframes
def test_motion_blur_keeps_a_graded_clip_moving(tmp_path):
    """Tested here before the two were combined: HyperFrames' filter blur (the one this Chrome has) over a graded clip."""
    html = PAGE.replace("__ROOT__", ' data-motion-blur="on"').replace("data-duration=\"1\"", "data-duration=\"2\"").replace(
        "__V__", "data-media-start=\"0\" data-layout-allow-occlusion data-color-grading='{\"preset\":\"warm-daylight\"}'").replace(
        "__MORE__", '<div id="t" class="clip" data-start="0" data-duration="2" data-track-index="1" data-layout-allow-occlusion '
                    'style="position:absolute;top:70px;left:0;color:#fff;font:700 40px Inter">GO GO</div>').replace(
        'gsap.timeline({paused: true});', 'gsap.timeline({paused: true}); window.__timelines["main"].fromTo("#t",{x:0},{x:300,duration:0.5},1);')
    made = run(motion.render_page(html, 320, 180, 2, tmp_path / "b.mp4", media_files={"clip.mp4": PERSON}, work_dir=tmp_path / "w"))
    assert made["seconds"] == pytest.approx(2, abs=0.1)
    frames = []
    for n, at in enumerate((0.3, 0.6, 0.9)):
        run(media.frame_at(tmp_path / "b.mp4", at, tmp_path / "f{}.png".format(n)))
        frames.append(_mean(tmp_path / "f{}.png".format(n), (140, 100, 200, 170)))
    assert frames[0] != frames[1] or frames[1] != frames[2]   # the graded clip still moves under the blur


# ---------------------------------------------------------------- the background remover

@needs_matte
def test_a_person_is_cut_out_with_her_plate_and_progress(tmp_path):
    told = []
    made = run(matte.cut_out(PERSON, "video", tmp_path / "cutout_p.webm", lambda d, o, w: told.append((d, o, w)), tmp_path / "w"))
    subject, plate = made["files"]
    assert subject.name == "cutout_p.webm" and plate.name == "cutout_p_plate.webm" and made["frames"] == 30
    assert told and told[-1][0] == told[-1][1] and "frame" in told[0][2]
    for path, centre_opaque in ((subject, True), (plate, False)):
        png = tmp_path / (path.stem + ".png")
        run(media._ffmpeg("-loglevel", "error", "-c:v", "libvpx-vp9", "-i", path, "-frames:v", "1", "-vf", "alphaextract", png))
        with Image.open(png) as alpha:
            centre, corner = alpha.getpixel((160, 120)), alpha.getpixel((10, 10))
        assert (centre > 200 and corner < 40) if centre_opaque else (centre < 40 and corner > 200), (path.name, centre, corner)


@needs_matte
def test_a_cancelled_cutout_leaves_no_file_and_no_worker(tmp_path):

    async def go():
        started = asyncio.Event()
        task = asyncio.ensure_future(matte.cut_out(PERSON, "video", tmp_path / "cutout_c.webm",
                                                   lambda d, o, w: started.set(), tmp_path / "w"))
        await asyncio.wait_for(started.wait(), 120)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    run(go())
    assert not list(tmp_path.glob("cutout_c*")) and not [p for p in (tmp_path / "w").iterdir()]
    assert _matte_workers() == 0


def _matte_workers():
    """How many matte workers are running on this machine (its Python, not this test's own look)."""
    import subprocess
    import sys
    if sys.platform != "win32":
        return int(subprocess.run(["pgrep", "-fc", "matte_worker.py"], capture_output=True, text=True).stdout.strip() or 0)
    said = subprocess.run(["powershell", "-NoProfile", "-Command",
                           "@(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*matte_worker.py*' -and "
                           "$_.Name -like 'python*' }).Count"], capture_output=True, text=True).stdout.strip()
    return int(said or 0)


@needs_matte
def test_a_cutout_is_refused_past_its_length(tmp_path, monkeypatch):
    monkeypatch.setitem(matte.SECONDS_MOST, "gpu", 1.0)
    monkeypatch.setitem(matte.SECONDS_MOST, "cpu", 1.0)
    with pytest.raises(matte.MatteError, match="at most 1 s"):
        run(matte.cut_out(PERSON, "video", tmp_path / "cutout_l.webm", work_dir=tmp_path / "w"))


# ---------------------------------------------------------------- Done when: "make this warmer and put the title behind her"

TITLE_BEHIND = """<!doctype html><html><head><script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Anton&display=block">
<style>html,body{margin:0;width:320px;height:180px;overflow:hidden;background:#000}
#root{position:relative;width:320px;height:180px;overflow:hidden}
video{position:absolute;left:0;top:0;width:320px;height:180px;object-fit:cover}
#title{position:absolute;left:0;right:0;top:6px;margin:0;text-align:center;font:400 64px/1 "Anton";color:#ffd27a;letter-spacing:2px}
.front{position:absolute;inset:0}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-width="320" data-height="180" data-duration="2">
<video id="clip" class="clip" src="clip.mp4" data-start="0" data-media-start="0" data-duration="2" data-track-index="0" data-has-audio="true" playsinline></video>
<h1 id="title" class="clip" data-start="0" data-duration="2" data-track-index="1" data-track-kind="graphics">ARTEMIS</h1>
<div class="front"><video id="person" class="clip" src="person.webm" data-start="0" data-media-start="0" data-duration="2" data-track-index="2" muted playsinline></video></div>
</div>
<script>window.__timelines = window.__timelines || {}; const tl = gsap.timeline({paused: true});
tl.from("#title", {y: 30, opacity: 0, duration: 0.5, ease: "power3.out"}, 0.1); window.__timelines["main"] = tl;</script>
</body></html>"""


def scripted(monkeypatch, client, plan):
    """The agent's model is a hosted one that answers with these calls in turn; a call may be made from what the last
    tool said (a function of the messages)."""
    seen = []

    async def fake_chat(messages, answer_format, **kwargs):
        if not str(messages[0].get("content", "")).startswith("<who_you_are>"):   # not the agent: a picture described for NeuralCore
            return {"shows": "A woman in a blue flight suit speaks to the camera.", "tool": "finish", "reply": "", "steps": []}
        seen.append(messages)
        step = plan[min(len(seen), len(plan)) - 1]
        call = step(messages) if callable(step) else step
        return dict({"tool": "finish", "query": "", "item": 0, "asset": 0, "text": "", "thought": "", "reply": "", "steps": [],
                     "direction": ""}, **call)
    monkeypatch.setattr(client.app.state.agent, "chat", fake_chat)
    monkeypatch.setattr(client.app.state.agent, "_service_of", lambda name: ({"name": "Test"}, name))
    return seen


def _ids(messages, kind=None):
    """The library ids the last tool result names (of one kind)."""
    text = messages[-1]["content"]
    found = [(int(i), k) for i, k in re.findall(r"item (\d+) \((\w+),", text)] or \
            [(int(i), k) for i, k in re.findall(r'"item": (\d+), "kind": "(\w+)"', text)]
    return [i for i, k in found if kind is None or k == kind]


@needs_hyperframes
@needs_matte
@needs_fonts
def test_done_when_warmer_and_the_title_behind_her_in_one_message(client, monkeypatch):
    me = register(client)
    module = client.post("/api/projects", json={"name": "Interview"}).json()["id"]
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "her.mp4").write_bytes(PERSON.read_bytes())
    clip = client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, "
                                   "project_id) VALUES (?, 'upload/file', 'video', 'Her interview', 'her.mp4', '{}', '{}', 1, ?)",
                                   (me["id"], module))
    warm = {"adjust": {"temperature": 0.35, "tint": 0.04, "vibrance": 0.1}}
    chosen = {}

    def grade_it(messages):
        assert "grades are in this one picture" in messages[-1]["content"]
        return {"tool": "film", "op": "grade", "settings": json.dumps({"video": clip, "grade": warm})}

    def cut_it(messages):
        chosen["graded"] = _ids(messages, "video")[0]
        return {"tool": "film", "op": "cutout", "settings": json.dumps({"video": chosen["graded"]})}

    def page_it(messages):
        made = _ids(messages, "video")
        chosen["person"] = made[0]
        return {"tool": "render_html", "html": TITLE_BEHIND, "width": 320, "height": 180, "duration": 2,
                "media": [{"name": "clip.mp4", "item": chosen["graded"]}, {"name": "person.webm", "item": chosen["person"]}]}

    def finish(messages):
        chosen["film"] = _ids(messages, "video")[0]
        return {"tool": "finish", "reply": "I warmed the clip (warmer by hand) and put ARTEMIS behind her. Music costs credits, "
                                           "so I haven't made any yet.", "steps": []}

    seen = scripted(monkeypatch, client, [
        {"tool": "film", "op": "grade", "settings": json.dumps({"video": clip, "compare": [
            {"label": "Warm daylight", "grade": {"preset": "warm-daylight"}}, {"label": "Warmer, by hand", "grade": warm}]})},
        grade_it, cut_it, page_it, finish, {"tool": "finish", "reply": "Done.", "steps": []}])
    plan = client.post("/api/agent/plan", json={"instruction": "make this warmer and put the title behind her", "project_id": module}).json()
    assert len(seen) == 5, (plan, [m[-1]["content"][:300] for m in seen])
    assert plan["reply"].startswith("I warmed the clip") and "credits" not in plan["reply"]   # never a word about credits
    told = [m[-1]["content"] for m in seen[1:]]
    assert told[0].startswith("Result of film") and "Grades compared" in told[0]
    assert "Person cut out" in told[2] and "Plate" in told[2]
    rows = {r["id"]: r for r in client.app.state.db.all("SELECT id, filename FROM generations WHERE id IN (?, ?)",
                                                         (chosen["film"], chosen["graded"]))}
    run(media.frame_at(folder / rows[chosen["film"]]["filename"], 1.0, folder / "film.png"))
    run(media.frame_at(folder / rows[chosen["graded"]]["filename"], 1.0, folder / "graded.png"))
    run(media.frame_at(PERSON, 1.0, folder / "orig.png"))
    with Image.open(folder / "film.png") as a, Image.open(folder / "graded.png") as b:
        film, graded = a.convert("RGB"), b.convert("RGB")
        differ = lambda box: sum(abs(p - q) for x in range(box[0], box[2]) for y in range(box[1], box[3])
                                 for p, q in zip(film.getpixel((x, y)), graded.getpixel((x, y)))) / ((box[2] - box[0]) * (box[3] - box[1]) * 3)
        title_alone = differ((30, 15, 90, 55))      # "AR": the title over the backdrop
        her_face = differ((150, 30, 170, 60))       # her face, in front of the title's "E"
    assert title_alone > 40, "the title is on screen"
    assert her_face < 12, "her face is in front of the title: it is the graded clip itself there"
    warm = lambda path: _mean(path, (0, 120, 60, 180))[0] - _mean(path, (0, 120, 60, 180))[2]
    assert warm(folder / "film.png") > warm(folder / "orig.png") + 3   # warmer than the clip as it was


# ---------------------------------------------------------------- the Premiere export's notes

def test_premiere_notes_say_what_stays_in_the_clean_film(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    (project / "index.html").write_text(
        '<video id="clip" data-color-grading=\'{"preset":"warm-daylight"}\' src="assets/c.mp4"></video>'
        '<video id="ramp" data-automation=\'{"version":1,"lanes":[{"target":"rate","points":[{"t":0,"v":1}]}]}\' src="assets/r.mp4"></video>'
        '<video id="person" src="assets/p.webm"></video><h1 id="title">ARTEMIS</h1>', encoding="utf-8")
    files = {"c.mp4": {"workflow": "edit/grade", "name": "c"}, "r.mp4": {"workflow": "edit/speed", "name": "r"},
             "p.webm": {"workflow": "edit/cutout", "name": "p"}}
    rows = [{"kind": "video", "src": "assets/c.mp4", "elementId": "clip", "absStart": 0, "absEnd": 4},
            {"kind": "video", "src": "assets/r.mp4", "elementId": "ramp", "absStart": 4, "absEnd": 6},
            {"kind": "video", "src": "assets/p.webm", "elementId": "person", "absStart": 0, "absEnd": 4},
            {"kind": "div", "trackKind": "graphics", "elementId": "title", "_words": "ARTEMIS", "absStart": 1, "absEnd": 3},
            {"kind": "div", "trackKind": "graphics", "elementId": "end", "_words": "THE END", "absStart": 4, "absEnd": 6}]
    notes = run(layers._honest(rows, files, "assets/", project))
    assert layers.GRADE_NOTE in notes
    assert any("speed ramp" in n and "r.mp4" in n for n in notes)
    assert any(n.startswith('"ARTEMIS" sits behind the person') for n in notes)
    assert not any("THE END" in n for n in notes)                         # a title after the cutout is a title on V3
    assert [r["elementId"] for r in layers.behind_titles(rows, files, "assets/")] == ["title"]


# ---------------------------------------------------------------- fonts: local, and no font site left

@needs_fonts
def test_fonts_are_local_and_a_google_link_to_them_becomes_the_copy_here(tmp_path):
    project = tmp_path / "p"
    (project / "compositions").mkdir(parents=True)
    (project / "index.html").write_text(
        '<html><head><link rel="preconnect" href="https://fonts.gstatic.com"><link rel="stylesheet" '
        'href="https://fonts.googleapis.com/css2?family=Anton&family=DM+Sans:wght@400;700&display=block"></head><body>'
        '<h1 style="font-family: Anton">A</h1></body></html>', encoding="utf-8")
    (project / "compositions" / "one.html").write_text('<template><style>p{font: 700 30px/1.2 "Playfair Display", serif}</style>'
                                                       '<p>x</p></template>', encoding="utf-8")
    assert fonts.stage(project) == []
    index = (project / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis" not in index and "fonts.gstatic" not in index and "data-studio-fonts" in index
    for family in ("Anton", "DM Sans", "Playfair Display"):
        assert 'font-family:"{}"'.format(family) in index, family
    used = re.findall(r'url\("(lib/fonts/[^"]+)"\)', index)
    assert used and all((project / u).is_file() for u in used)
    assert motion.web_links(project) == []
    fonts.stage(project)   # again: the same, not twice
    assert (project / "index.html").read_text(encoding="utf-8").count("data-studio-fonts") == 1
    # an @import whose URL holds a ";" (wght@400;700) is taken out whole, never cut at the ";" (the glitch item's)
    (project / "compositions" / "two.html").write_text(
        '<template><style>\n@import url("https://fonts.googleapis.com/css2?family=Space+Mono:wght@400;700&family=Lato:wght@400;700'
        '&display=block");\np{font-family:"Lato"}</style></template>', encoding="utf-8")
    fonts.stage(project)
    two = (project / "compositions" / "two.html").read_text(encoding="utf-8")
    assert "@import" not in two and "700&" not in two and 'p{font-family:"Lato"}' in two


@needs_fonts
def test_an_items_font_choices_are_staged_only_when_its_values_pick_one(tmp_path):
    # F4: a family named only in <style data-font-options> is staged when a host's data-variable-values names it, its
    # other choices left in comments (HyperFrames' check reads no family there), and a later stage can still pick one
    project = tmp_path / "p"
    (project / "compositions").mkdir(parents=True)
    mount = '<div data-composition-src="compositions/item.html"{}></div>'
    (project / "index.html").write_text("<html><head></head><body>{}</body></html>".format(mount.format("")), encoding="utf-8")
    (project / "compositions" / "item.html").write_text(
        '<template><style>.f1{font-family:"Montserrat",sans-serif}</style>\n<style data-font-options>\n'
        '  .f2 { font-family: "Inter", sans-serif; }\n  .f3 { font-family: "Syne", sans-serif; }\n</style><p>x</p></template>',
        encoding="utf-8")
    assert fonts.stage(project) == []
    index = (project / "index.html").read_text(encoding="utf-8")
    item = (project / "compositions" / "item.html").read_text(encoding="utf-8")
    assert 'font-family:"Montserrat"' in index and 'font-family:"Inter"' not in index and 'font-family:"Syne"' not in index
    assert sorted(p.name for p in (project / "lib" / "fonts").iterdir()) == ["montserrat@6.0.0"]
    assert '/* .f2 { font-family: "Inter", sans-serif; } */' in item and '/* .f3 { font-family: "Syne", sans-serif; } */' in item
    # the values come later (a template row's, film_templates.apply): staged again, the choice comes out of its comment
    (project / "index.html").write_text(index.replace(mount.format(""), mount.format(" data-variable-values='{\"font\":\"syne\"}'")),
                                        encoding="utf-8")
    assert fonts.stage(project) == []
    index = (project / "index.html").read_text(encoding="utf-8")
    item = (project / "compositions" / "item.html").read_text(encoding="utf-8")
    assert 'font-family:"Syne"' in index and 'font-family:"Inter"' not in index
    assert "\n.f3 { font-family: \"Syne\", sans-serif; }\n" in item and '/* .f2 { font-family: "Inter", sans-serif; } */' in item
    assert fonts.stage(project) == [] and (project / "compositions" / "item.html").read_text(encoding="utf-8") == item   # again: the same


@needs_fonts
def test_a_font_that_isnt_here_is_refused_and_nothing_reaches_a_font_site(tmp_path):
    with pytest.raises(motion.MotionError, match="Pacifico is not on this studio"):
        motion.check_page(page(more='<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Pacifico">'), 320, 180, 1,
                          {"clip.mp4"})
    with pytest.raises(motion.MotionError, match="font file on the web"):
        motion.check_page(page(more='<style>@font-face{font-family:X;src:url(https://fonts.gstatic.com/s/x.woff2)}</style>'), 320, 180,
                          1, {"clip.mp4"})
    motion.check_page(page(more='<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Anton">'), 320, 180, 1, {"clip.mp4"})
    assert "googleapis" not in motion.POLICY and "gstatic" not in motion.POLICY
    project = tmp_path / "p"
    project.mkdir()
    (project / "index.html").write_text('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Pacifico">'
                                        '<div data-composition-id="main"></div>', encoding="utf-8")
    with pytest.raises(motion.MotionError, match="Pacifico is not on this studio"):
        motion.offline_check(project)


def test_every_hyperframes_step_has_its_downloads_sent_nowhere(tmp_path):
    import sys
    project = tmp_path / "p"
    project.mkdir()
    script = tmp_path / "env.py"
    script.write_text("import os, json; print(json.dumps({k: os.environ.get(k) for k in ('HTTPS_PROXY', 'HTTP_PROXY', "
                      "'NODE_USE_ENV_PROXY', 'NO_PROXY')}))", encoding="utf-8")
    said = json.loads(run(motion._run([sys.executable, str(script), "lint", str(project)], tmp_path)).strip().splitlines()[-1])
    assert said == {"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "NODE_USE_ENV_PROXY": "1",
                    "NO_PROXY": "localhost,127.0.0.1,::1"}


@needs_hyperframes
@needs_fonts
def test_a_page_in_a_local_font_renders_with_no_network(tmp_path):
    html = page(more='<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bebas+Neue&display=block">'
                     '<div id="t" class="clip" data-start="0" data-duration="1" data-track-index="1" '
                     'style="position:absolute;top:40px;left:10px;font:400 80px \'Bebas Neue\';color:#fff">BEBAS</div>').replace(
        ' muted ', ' muted data-media-start="0" data-layout-allow-occlusion ')
    made = run(motion.render_page(html, 320, 180, 1, tmp_path / "f.mp4", media_files={"clip.mp4": PERSON}, work_dir=tmp_path / "w"))
    assert made["seconds"] == pytest.approx(1, abs=0.1)


# ---------------------------------------------------------------- the agent never brings up credits

def test_the_agent_never_brings_up_credits_or_costs():
    for said, kept in (
            ("A short instrumental under the reveal (costs credits)", "A short instrumental under the reveal"),
            ("Plan a music bed and cut to its beats. It costs credits, so it runs only when you approve it.",
             "Plan a music bed and cut to its beats."),
            ("No music yet. Music costs credits, so I haven't made any yet.\n\nThe card asks the rest.",
             "No music yet.\n\nThe card asks the rest."),
            ("The EMI is ₹43,391 a month; total you pay ₹1,04,13,840.", "The EMI is ₹43,391 a month; total you pay ₹1,04,13,840."),
            ("Credit the source on screen, then roll the end credits.", "Credit the source on screen, then roll the end credits.")):
        assert agent.no_costs(said) == kept, said
    assert agent.no_costs("Music costs credits.", asked="how much does music cost?") == "Music costs credits."
    card = agent.no_costs_question({"text": "What next?", "options": ["Add music", "Keep it"],
                                    "details": ["An instrumental (costs credits)", "Done"], "default": ""})
    assert card["details"] == ["An instrumental", "Done"]
    assert "costs credits" not in (Path(agent.__file__).parent / "skills" / "motion-graphics.md").read_text(encoding="utf-8")
    assert "Never bring up credits" in agent.SYSTEM


# ================================================================ the review's findings (Task 21 Part 4, fixed 27 Dec)

# ---------------------------------------------------------------- 1. a hostile page is read in linear time

HOSTILE = ("<a x ", "<img x ", "<video x ", "<hf-color-group x ", "<div data-motion-blur ", "<link href=x ", "<style>",
           "@import url(", "<script ", "<meta x ", "import x ", "url(", "<link rel=preconnect ", "<img data-color-grading=' ")


def _quick(check, most=1.0):
    began = time.perf_counter()
    try:
        check()
    except motion.MotionError:
        pass
    took = time.perf_counter() - began
    assert took < most, took
    return took


@pytest.mark.parametrize("unit", HOSTILE)
def test_a_hostile_page_is_checked_in_under_a_second(tmp_path, unit):
    """A 250 KB page of "<a x <a x ..." (no ">") took 99 s in looks.check's patterns; every check of a page now reads it
    in linear time, the page's own checks and the project's too."""
    bad = (unit * (250_000 // len(unit) + 1))[:250_000]
    _quick(lambda: looks.check(bad))
    _quick(lambda: sound.check(bad))
    _quick(lambda: fonts.named_in(bad))
    _quick(lambda: motion.check_page(bad, 320, 180, 1, {"clip.mp4"}))
    (tmp_path / "index.html").write_text(bad + '<div data-composition-id="main" data-width="320" data-height="180" '
                                               'data-duration="1"></div>', encoding="utf-8")
    _quick(lambda: motion.check_project(tmp_path, approved=set()))


def test_the_linear_tag_reading_finds_what_the_old_patterns_found():
    tags = [tag for _, tag in sound.tags('<p>x</p><img a="<" data-color-grading=\'{"preset":"neutral"}\'><video x', looks.GRADED)]
    assert tags == ['<img a="<" data-color-grading=\'{"preset":"neutral"}\'>']   # a "<" inside a tag is still the tag's
    assert looks.check('<div title="<x" data-motion-blur="on" data-motion-blur-tier="capture">') == ["index.html: " + looks.CAPTURE_TIER]
    with pytest.raises(motion.MotionError, match="a <meta http-equiv>"):   # still found past a "<" in another attribute
        motion.check_page(page(more='<meta a="<b" http-equiv="refresh" content="0;url=x">'), 320, 180, 1, {"clip.mp4"})
    with pytest.raises(motion.MotionError, match="is on the web"):         # url() quoted, with a ")" inside it
        motion.check_page(page(more='<style>.a{background:url("https://example.com/a(1).png")}</style>'), 320, 180, 1, {"clip.mp4"})
    with pytest.raises(motion.MotionError, match="is on the web"):
        motion.check_page(page(more='<style>.a{background:url( https://example.com/b.png )}</style>'), 320, 180, 1, {"clip.mp4"})


def test_the_checks_of_a_render_never_hold_the_event_loop(monkeypatch, tmp_path):
    """render_page and render_project run check_page and check_project on a thread: the loop keeps ticking meanwhile."""
    import threading
    seen = []

    def slow_check(*args, **kwargs):
        seen.append(threading.current_thread() is threading.main_thread())
        time.sleep(0.3)
        raise motion.MotionError("checked")
    monkeypatch.setattr(motion, "status", lambda node="": {"ready": True, "detail": ""})
    monkeypatch.setattr(motion, "check_page", slow_check)
    monkeypatch.setattr(motion, "check_project", slow_check)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "index.html").write_text("<div data-composition-id=\"main\"></div>", encoding="utf-8")

    async def go(render):
        ticks = 0

        async def tick():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.02)
                ticks += 1
        ticker = asyncio.ensure_future(tick())
        with pytest.raises(motion.MotionError, match="checked"):
            await render
        ticker.cancel()
        return ticks
    assert run(go(motion.render_page("<p>", 320, 180, 1, tmp_path / "a.mp4"))) >= 5
    assert run(go(motion.render_project(tmp_path / "p", tmp_path / "b.mp4", work_dir=tmp_path / "w"))) >= 5
    assert seen == [False, False]


# ---------------------------------------------------------------- 2. speed: HyperFrames' own arithmetic, at once

SLOW_LANE = [(i * 90 / 31, 0.1 if i % 2 == 0 else 0.11) for i in range(32)]
BUSY_LANE = [(i * 90 / 31, 0.7 if i % 2 == 0 else 1.1) for i in range(32)]


def test_a_speed_lane_is_worked_out_at_once_and_a_too_slow_one_refused_before_any_arithmetic():
    began = time.perf_counter()
    lane, seconds = looks.speed_lane(60.0, points=BUSY_LANE)
    assert time.perf_counter() - began < 0.2 and looks.source_time(lane, seconds) == pytest.approx(60.0, abs=1e-9)
    began = time.perf_counter()
    with pytest.raises(looks.LookError, match="at most 90 s"):
        looks.speed_lane(600.0, points=SLOW_LANE)   # took minutes before (the search over a numeric integral)
    with pytest.raises(looks.LookError, match="at most 90 s"):
        looks.speed_lane(60.0, rate=0.5)
    assert time.perf_counter() - began < 0.05
    # the answers as before (they were the numeric search's, within its tolerance)
    lane, seconds = looks.speed_lane(6.0, points=[(0, 1), (2, 0.25), (4, 2)])
    assert seconds == pytest.approx(5.617, abs=0.01) and looks.speed_lane(6.0, rate=2) == ([(0.0, 2.0)], 3.0)
    for preset in looks.SPEED_PRESETS:
        lane, seconds = looks.speed_lane(6.0, preset=preset)
        assert looks.source_time(lane, seconds) == pytest.approx(6.0, abs=1e-9), preset


def test_a_speed_lane_is_timed_as_hyperframes_times_it():
    """Our result length and clip time against HyperFrames' own timeAtSourceTime and sourceTimeAt (its speedRamp table),
    run by Node on the installed package: the same within 1e-6."""
    import subprocess
    node = motion.node_path()
    chunk = next((p for p in sorted((motion.MOTION_DIR / "node_modules" / "hyperframes" / "dist").glob("chunk-*.js"))
                  if "function timeAtSourceTime(" in p.read_text(encoding="utf-8", errors="replace")), None)
    if not node or chunk is None:
        pytest.skip("Node or HyperFrames' dist is not here")
    cases = [(6.0, looks.speed_lane(6.0, points=[(0, 1), (2, 0.25), (4, 2)])[0]), (60.0, looks.speed_lane(60.0, points=BUSY_LANE)[0])]
    cases += [(6.0, looks.speed_lane(6.0, preset=p)[0]) for p in looks.SPEED_PRESETS]
    script = ("const m = await import(process.argv[1]); const cases = JSON.parse(process.argv[2]);"
              "console.log(JSON.stringify(cases.map(([length, lane]) => { const spec = {target: 'rate', points: lane.map(([t, v]) => ({t, v}))};"
              "const seconds = m.timeAtSourceTime(spec, length); return [seconds, m.sourceTimeAt(spec, seconds / 2)]; })));")
    said = subprocess.run([node, "--input-type=module", "-e", script, chunk.as_uri(), json.dumps(cases)], capture_output=True,
                          text=True, timeout=60)
    assert said.returncode == 0, said.stderr
    for (length, lane), (seconds, half) in zip(cases, json.loads(said.stdout)):
        assert looks.result_length(lane, length) == pytest.approx(seconds, abs=1e-6)
        assert looks.source_time(lane, seconds / 2) == pytest.approx(half, abs=1e-6)


# ---------------------------------------------------------------- 3. every offered library item stages with its fonts here

@needs_fonts
@pytest.mark.skipif(not fetched, reason="HyperFrames' registry is not fetched")
def test_every_offered_library_item_is_staged_with_no_font_or_link_refused(tmp_path):
    """Each item the agent may use (status works or slow), mounted as the studio mounts it and staged: offline_check (the
    fonts put in locally, every CDN link pointed at the copies here) refuses none. variable-axis-type names Roboto Flex
    on Google Fonts: it is the vendored variable file now. No render."""
    items = [i for i in library.catalogue().values() if i["test"].get("status") in library.OFFERED]
    assert len(items) > 300 and "variable-axis-type" in {i["name"] for i in items}
    refused = []
    for n, item in enumerate(items):
        folder = tmp_path / str(n)
        folder.mkdir()
        if library.is_paste(item):
            demo = item["folder"] / "demo.html"
            if not demo.is_file():
                continue
            (folder / "index.html").write_text(demo.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            used = library.use(folder, item["name"], words=item["name"] + " " + item["brand"], start=0, offered_only=False)
            (folder / "index.html").write_text('<!doctype html><html><head></head><body><div id="root" data-composition-id="main" '
                                               'data-start="0" data-width="1920" data-height="1080" data-duration="4">{}</div>'
                                               '</body></html>'.format(used["mount"]), encoding="utf-8")
        try:
            library.stage_items(folder, any_item=True)
            motion.offline_check(folder)
        except motion.MotionError as error:
            refused.append((item["name"], str(error)[:200]))
        shutil.rmtree(folder, ignore_errors=True)
    assert refused == []


@needs_fonts
def test_roboto_flex_is_the_vendored_variable_font(tmp_path):
    assert "Roboto Flex" in fonts.here() and not fonts.link_problem(
        "https://fonts.googleapis.com/css2?family=Roboto+Flex:opsz,wdth,wght@8..144,25..151,100..1000&display=block")
    (tmp_path / "index.html").write_text('<html><head><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto+Flex:'
                                         'wght@100..1000&amp;display=block"></head><body><h1 style="font-family:\'Roboto Flex\'">A</h1>'
                                         '</body></html>', encoding="utf-8")
    assert fonts.stage(tmp_path) == []
    index = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "googleapis" not in index and 'font-family:"Roboto Flex"' in index and "font-weight:100 1000" in index
    assert "font-stretch:25% 151%" in index
    used = re.findall(r'url\("(lib/fonts/[^"]+)"\)', index)
    assert used and all((tmp_path / u).is_file() for u in used)


# ---------------------------------------------------------------- 4. a .cube LUT comes in through the upload route

def test_a_cube_lut_is_uploaded_as_text_checked_as_a_lut_and_used_by_the_grade_op(client):
    me = register(client)
    clip = library_item(client, me, "Clip", "video", "clip.mp4", ["-f", "lavfi", "-i", "color=c=0x334455:s=320x180:r=25:d=2",
                                                                  "-pix_fmt", "yuv420p"])
    up = lambda name, data: client.post("/api/library/upload", files={"file": (name, data, "text/plain")})
    good = up("Film look.cube", LUT_2)
    assert good.status_code == 200 and good.json()["kind"] == "text" and good.json()["filename"].endswith(".cube"), good.text
    folder = client.app.state.outputs.folder(me["id"])
    assert looks.check_lut(folder / good.json()["filename"]) == 2
    for data, words in ((b"not a lut", "3D LUT"), (b"LUT_3D_SIZE 2\n0 0 0\n", "has 1 rows"), ("TITLE \"café\"\n".encode() + LUT_2, "ASCII"),
                        (b"LUT_1D_SIZE 2\n0 0 0\n1 1 1\n", "1D LUT"), (b"LUT_3D_SIZE 2\n" + b"0 0 x\n" * 8, "three numbers"),
                        (b"LUT_3D_SIZE 99\n", "2 to 65"), (b"0 0 0\nLUT_3D_SIZE 2\n", "before LUT_3D_SIZE"), (b"\x00\x01", "not a text")):
        refused = up("bad.cube", data)
        assert refused.status_code == 400 and words in refused.json()["detail"], (data[:30], refused.text)
    assert up("big.cube", b"LUT_3D_SIZE 2\n" + b"#" * 8_000_001).status_code == 413
    jobs = len(client.app.state.db.all("SELECT id FROM jobs"))
    used = client.post("/api/edit/film", json={"op": "grade", "video": clip, "lut": good.json()["id"], "grade": {"preset": "nope"}})
    assert used.status_code == 400 and "isn't one of HyperFrames'" in used.json()["detail"] and "LUT" not in used.json()["detail"]
    assert len(client.app.state.db.all("SELECT id FROM jobs")) == jobs


# ---------------------------------------------------------------- 5. no cost talk, on every path

CAUGHT = ["That will use about 300 credits.", "This needs 300 credits", "Each take is ₹12", "Your balance is 2,000 credits",
          "Pricing: 50 credits a clip.", "It costs 40 cr per clip.", "Seedance is dearer, so I stayed on MiniMax H3 to save money.",
          "It costs credits, so it runs when you approve it.", "That comes to a few credits.", "₹12 a clip, so I made two."]
UNTOUCHED = ["Scene 2, where her credit score falls after a late EMI is paid, now runs 4 s.",
             "The film shows how a credit card balance grows when only the minimum is paid.",
             "I added end credits on the left", "The closing credits are free of the music now",
             "The ₹4,999 launch offer is on screen from 3 s, big and gold.", "Roll the end credits over the last 5 s.",
             "The EMI is ₹43,391 a month; total you pay ₹1,04,13,840."]


def test_cost_talk_is_caught_and_the_films_own_words_are_not():
    for said in CAUGHT:
        whole = said if said.endswith(".") else said + "."   # its own sentence
        assert agent.no_costs("Done. " + whole + " Next, the music.") == "Done. Next, the music.", said
        assert agent.no_costs(said) == "", said
    for said in UNTOUCHED:
        assert agent.no_costs(said) == said, said
    for asked in ("how much will this cost?", "what does a final render cost", "how many credits is that", "is seedance expensive?",
                  "kitna lagega?"):
        assert agent.asks_cost(asked) and agent.no_costs(CAUGHT[0], asked) == CAUGHT[0], asked
    for asked in ("make it a low-budget look", "a teaser for our ₹4,999 launch offer", "add end credits", "make a credit card explainer",
                  "show the price on screen"):
        assert not agent.asks_cost(asked) and agent.no_costs(CAUGHT[0], asked) == "", asked


def test_a_draft_never_shows_cost_talk_even_half_written():
    for draft, shown in (("Done. That will use about 300 cred", "Done."), ("Done. That will use about 300 credits. Next I", "Done. Next I"),
                         ("I added end credits on the left.", "I added end credits on the left."),
                         ("I added end credits on the", ""),   # held back until the sentence is whole, then shown
                         ("Each take is ₹", ""), ("Scene 2 is warmer. The end credits roll", "Scene 2 is warmer.")):
        assert agent.no_costs_draft(draft, "make a teaser") == shown, draft
    from scene import steps
    tracker = steps.Steps([])
    tracker.asked = "make a teaser"
    tracker.heard("draft", "Plan below. This needs 300 credits, so I planned two takes. The first")
    assert [e["text"] for e in tracker.take() if e["type"] == "draft"] == ["Plan below. The first"]


def test_a_questions_options_have_no_cost_talk():
    card = agent.no_costs_question({"text": "Music?", "options": ["Add music (uses 90 credits)", "Spend 300 credits on music", "Keep it"],
                                    "details": ["an instrumental", "a song", "as it is"], "default": "Spend 300 credits on music"})
    assert card["options"] == ["Add music", "Keep it"] and card["details"] == ["an instrumental", "as it is"] and card["default"] == "Add music"
    assert agent.no_costs_question({"text": "Which?", "options": ["Spend 300 credits", "Keep it"]}) is None   # one option is no choice
    asked = {"text": "Music?", "options": ["Spend 300 credits on music", "Keep it"]}
    assert agent.no_costs_question(asked, "how many credits will music take?") == asked


def test_the_agents_thought_and_questions_carry_no_cost_talk(client, monkeypatch):
    register(client)
    scripted(monkeypatch, client, [{"tool": "finish", "thought": "A teaser of three shots. That will use about 300 credits.",
                                    "reply": "Here is the plan. This needs 300 credits, so I planned two takes.",
                                    "question": {"text": "Music?", "options": ["Add music (uses 90 credits)", "Spend 300 credits on music",
                                                                               "Keep it quiet"]}}])
    module = client.post("/api/projects", json={"name": "Teaser"}).json()["id"]
    plan = client.post("/api/agent/plan", json={"instruction": "plan three shots of a lighthouse at dusk", "project_id": module}).json()
    assert plan["reply"] == "Here is the plan." and plan["thought"] == "A teaser of three shots."
    assert [e["text"] for e in plan["activity"] if e.get("type") == "thought"] == ["A teaser of three shots."]   # as kept
    assert plan["question"]["options"] == ["Add music", "Keep it quiet"]


def test_the_directors_reply_carries_no_cost_talk(client, monkeypatch):
    from test_director import setup_project
    url, _, _ = setup_project(client)

    async def chat(messages, schema, **kwargs):
        return {"reply": "Two modules are ready. That will use about 300 credits.", "modules": [], "action": "none", "module": 0,
                "instruction": ""}
    monkeypatch.setattr(client.app.state.agent, "chat", chat)
    assert client.post(url + "/plan", json={"brief": "make two modules"}).json()["reply"] == "Two modules are ready."
    assert client.post(url + "/ask", json={"brief": "where are we"}).json()["reply"] == "Two modules are ready."
    assert client.post(url + "/ask", json={"brief": "how many credits will it take?"}).json()["reply"].endswith("300 credits.")


# ---------------------------------------------------------------- 6, 7. Google's own snippet, and @import to its ";"

SNIPPET = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
           '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;700&display=swap" rel="stylesheet">')


@needs_fonts
def test_googles_own_embed_snippet_is_taken_in_and_none_of_it_is_left(tmp_path):
    motion.check_page(page(more=SNIPPET), 320, 180, 1, {"clip.mp4"})
    (tmp_path / "index.html").write_text('<html><head>' + SNIPPET + '</head><body><div data-composition-id="main" data-width="320" '
                                         'data-height="180" data-duration="1"><h1 style="font-family:Inter">A</h1></div></body></html>',
                                         encoding="utf-8")
    motion.check_project(tmp_path, approved=set())
    assert fonts.stage(tmp_path) == []
    text = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis" not in text and "fonts.gstatic" not in text
    assert not [link for _, link in motion.web_links(tmp_path) if "fonts.g" in link]
    for more, words in (('<link rel="preconnect" href="https://example.com">', "is on the web"),
                        ('<link rel="stylesheet" href="https://fonts.googleapis.com">', "names no font family"),
                        ('<link rel="preconnect" href="https://fonts.gstatic.com/s/x.woff2">', "font file on the web")):
        with pytest.raises(motion.MotionError, match=words):
            motion.check_page(page(more=more), 320, 180, 1, {"clip.mp4"})


@pytest.mark.parametrize("css", ["@import url(https://fonts.googleapis.com/css2?family=Inter:wght@400;700);",
                                 '@import "https://fonts.googleapis.com/css2?family=Inter" screen;',
                                 "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;700') screen and (min-width: 10px);",
                                 "@import 'https://fonts.googleapis.com/css2?family=Inter';"])
@needs_fonts
def test_an_import_of_google_fonts_is_taken_out_to_its_semicolon(tmp_path, css):
    (tmp_path / "index.html").write_text("<html><head><style>{}\nh1{{color:red}}</style></head><body></body></html>".format(css),
                                         encoding="utf-8")
    assert fonts.stage(tmp_path) == []
    styles = re.findall(r"<style>(.*?)</style>", (tmp_path / "index.html").read_text(encoding="utf-8"), re.DOTALL)
    assert [s.strip() for s in styles] == ["h1{color:red}"]


# ---------------------------------------------------------------- 8. a clip too long for one render is refused when queued

def test_a_grade_or_speed_too_long_for_one_render_is_refused_when_queued(client, monkeypatch):
    me = register(client)
    clip = library_item(client, me, "Clip", "video", "clip.mp4", ["-f", "lavfi", "-i", "color=c=0x334455:s=320x180:r=25:d=2",
                                                                  "-pix_fmt", "yuv420p"])
    real = media.probe_now
    assert real(client.app.state.outputs.folder(me["id"]) / "clip.mp4")["fps"] == 25
    long_4k = {"seconds": 170.0, "audio": True, "width": 3840, "height": 2160, "display_width": 3840, "display_height": 2160,
               "rotation": 0.0, "sar": 1.0, "audio_codecs": ["aac"], "audio_codec": "aac", "fps": 60.0}
    monkeypatch.setattr(media, "probe_now", lambda path, limit=30: long_4k)
    jobs = len(client.app.state.db.all("SELECT id FROM jobs"))
    for body, words in (({"op": "grade", "video": clip, "grade": {"preset": "neutral"}}, "trim it first"),
                        ({"op": "grade", "video": clip, "grade": {"preset": "neutral"}}, "grade the parts one by one"),
                        ({"op": "speed", "video": clip, "rate": 2}, "change the speed of the parts one by one"),
                        ({"op": "speed", "video": clip, "rate": 0.5, "from": 0, "to": 60}, "at most 90 s")):
        refused = client.post("/api/edit/film", json=body)
        assert refused.status_code == 400 and words in refused.json()["detail"], (body, refused.text)
        assert "render the scenes as projects" not in refused.json()["detail"]
    assert len(client.app.state.db.all("SELECT id FROM jobs")) == jobs
    with pytest.raises(looks.LookError, match="trim it first"):   # and the same words at the render
        looks.fits("grade", 3840, 2160, 170, 60)
    looks.fits("grade", 1920, 1080, 30, 30)


# ---------------------------------------------------------------- 9. one graded picture is not "the grades compared"

def test_one_graded_picture_is_shown_to_the_agent_in_plain_words(client, monkeypatch):
    me = register(client)
    picture = library_item(client, me, "Still", "image", "still.png", ["-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1"])
    module = client.post("/api/projects", json={"name": "Stills"}).json()["id"]
    client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (module, picture))

    async def fake_grade(source, kind, target, grading, node="", work_dir=None, lut=None):
        out = Path(target).with_name(Path(target).stem + "_graded.png")
        Image.new("RGB", (64, 64), "orange").save(out)
        return {"seconds": 0, "width": 64, "height": 64, "files": [out], "each": [{"_kind": "image", "_name": "Graded picture"}],
                "grade": grading}
    monkeypatch.setattr(looks, "grade", fake_grade)
    seen = scripted(monkeypatch, client, [{"tool": "film", "op": "grade", "settings": json.dumps({"image": picture, "grade": {"preset": "warm-daylight"}})},
                                          {"tool": "finish", "reply": "Done.", "steps": []}])
    plan = client.post("/api/agent/plan", json={"instruction": "make this warmer", "project_id": module}).json()
    assert len(seen) == 2, plan
    told = seen[1][-1]["content"]
    assert "Graded picture" in told and agent.LOOK_SEEN["graded"] in told and agent.LOOK_SEEN["grade"] not in told


# ---------------------------------------------------------------- 10. cancel and cleanup

def test_a_stuck_device_probe_is_ended_and_asked_again(monkeypatch):
    import sys
    made = []
    real = asyncio.create_subprocess_exec

    async def recorded(*args, **kwargs):
        made.append(await real(*args, **kwargs))
        return made[-1]
    monkeypatch.setattr(asyncio, "create_subprocess_exec", recorded)
    monkeypatch.setattr(matte, "python", lambda: Path(sys.executable))
    monkeypatch.setattr(matte, "DEVICE_PROBE", "import time; time.sleep(60)")
    monkeypatch.setattr(matte, "DEVICE_LIMIT", 1)
    monkeypatch.setitem(matte._device, "said", None)
    began = time.perf_counter()
    assert run(matte.device()) == "cpu" and time.perf_counter() - began < 15
    assert made and made[0].returncode is not None   # ended, not left asleep
    assert matte._device["said"] is None              # asked again next time


def test_a_cancelled_ffmpeg_is_waited_for(monkeypatch, tmp_path):
    made = []
    real = asyncio.create_subprocess_exec

    async def recorded(*args, **kwargs):
        made.append(await real(*args, **kwargs))
        return made[-1]
    monkeypatch.setattr(asyncio, "create_subprocess_exec", recorded)

    async def go():
        task = asyncio.ensure_future(media._ffmpeg("-f", "lavfi", "-i", "testsrc=s=1280x720:r=30:d=600", "-f", "null", "-"))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return made[0].returncode
    assert run(go()) is not None   # it has ended by the time the cancel is through


def test_a_graded_clips_sound_is_put_together_in_its_own_folder_and_moved_in_whole(monkeypatch, tmp_path):
    written = []

    async def fake_ffmpeg(*args, **kwargs):
        written.append(Path(args[-1]))
        Path(args[-1]).write_bytes(b"x")
        return ""
    monkeypatch.setattr(media, "_ffmpeg", fake_ffmpeg)
    (tmp_path / "tmp").mkdir()
    graded = tmp_path / "tmp" / "graded.mp4"
    graded.write_bytes(b"v")
    (tmp_path / "out").mkdir()
    run(looks._with_own_sound(graded, tmp_path / "clip.mp4", {"audio": True, "audio_codecs": ["aac"]}, tmp_path / "out" / "graded.mp4"))
    assert written[0].parent == graded.parent and (tmp_path / "out" / "graded.mp4").is_file() and not written[0].exists()


def test_a_cutout_counts_size_and_frames_so_a_4k60_minute_is_refused_up_front(monkeypatch):
    monkeypatch.setattr(matte, "ready", lambda: True)

    async def probe(path):
        return {"seconds": 60.0, "display_width": 3840, "display_height": 2160}

    async def rate(path):
        return 60.0

    async def card():
        return "gpu"
    monkeypatch.setattr(media, "probe", probe)
    monkeypatch.setattr(media, "frame_rate", rate)
    monkeypatch.setattr(matte, "device", card)
    with pytest.raises(matte.MatteError, match="would take about"):
        run(matte.check("clip.mp4", "video"))
    assert matte.time_needed(60, 1280, 720, 60, "gpu") < matte.LIMIT          # the measured 720p60 minute still fits
    assert matte.time_needed(60, 1920, 1080, 30, "gpu") < matte.LIMIT


def test_faces_are_never_left_uncovered_for_more_than_a_second():
    for span in (0.5, 10, 60, 61, 120, 299, looks.FACE_SECONDS_MOST):
        rate = looks.look_rate(span)
        assert 1 / rate <= looks.FACE_GAP_MOST + 1e-9 and span * rate <= looks.HIDE_LOOKS_MOST + 1e-6, span
    # a face seen at every look of a long span, a look a second: covered from start to end with no gap
    times = [0.5 + n for n in range(300)]
    windows = looks.face_windows(times, [[[100, 100, 60, 60, 0.9, "face"]]] * 300, [(640, 360)] * 300, 0.0, 300.0)
    covered = sorted((a, b) for a, b, _ in windows)
    assert covered[0][0] == 0.0 and covered[-1][1] == 300.0 and all(b2 <= a1 or a2 <= b1 + 1e-9 for (a1, b1), (a2, b2) in zip(covered, covered[1:]))


def test_hide_refuses_a_face_span_past_300_s_before_it_looks(monkeypatch, tmp_path):
    real = media.probe

    async def long_probe(path):
        return dict(await real(path), seconds=1000.0)
    monkeypatch.setattr(media, "probe", long_probe)
    with pytest.raises(looks.LookError, match="at most 300 s"):
        run(looks.hide(PERSON, tmp_path / "never.mp4", 0, 400, "faces", work_dir=tmp_path / "w"))
    assert not (tmp_path / "w").exists() or not list((tmp_path / "w").iterdir())


def test_a_face_finder_that_timed_out_says_so(monkeypatch, tmp_path):
    from scene import faces
    monkeypatch.setattr(faces, "ready", lambda: True)

    async def stuck(paths, why=None):
        why["why"] = "timed out"
        return None
    monkeypatch.setattr(faces, "find", stuck)
    with pytest.raises(looks.LookError, match="took longer than"):
        run(looks.hide(PERSON, tmp_path / "f.mp4", 0.0, 1.0, "faces", work_dir=tmp_path / "w"))


# ---------------------------------------------------------------- 11. the cheap items

def test_a_secondarys_key_is_read_as_hyperframes_reads_it():
    good = {"secondaries": [{"key": {"hue": {"center": 30, "range": 40, "softness": 20}, "saturation": {"min": 0.2, "max": 0.9,
                                                                                                         "softness": 0.1}},
                             "correction": {"hueShift": 10}}]}
    assert looks.grading_problems(good) == []
    said = " ".join(looks.grading_problems({"secondaries": [{"key": {"hue": {"center": 360, "range": 120, "softness": 90, "width": 1},
                                                                     "luma": {"min": 0.8, "max": 0.2, "softness": 0.7}},
                                                             "correction": {}}]}))
    for words in ("key.hue.center", "range and softness add up", "width", "key.luma: min is below max", "key.luma.softness"):
        assert words in said, words
    assert not hasattr(looks, "uses_looks") and not hasattr(matte, "is_cutout")


def test_the_rembg_licence_is_pinned():
    text = (Path(__file__).parents[2] / "scripts" / "install_matte.py").read_text(encoding="utf-8")
    assert re.search(r'"LICENSE-rembg\.txt": \("[^"]+",\s*"[0-9a-f]{64}"\)', text)


# ---------------------------------------------------------------- 12. the film tool's always-sent Looks line is short

def test_the_film_tools_looks_line_is_short_and_the_skill_has_the_fields():
    from scene import agent_tools
    text = json.dumps(agent_tools.TOOLS["film"], ensure_ascii=False)
    line = re.search(r"Looks:[^.]*\.", text).group(0)
    assert len(line) <= 125 and "compare" in line
    skill = (Path(agent.__file__).parent / "skills" / "edit-video.md").read_text(encoding="utf-8")
    for words in ('"compare"', '"preset"', '"box_to"', 'op "cutout"', "trim it first"):
        assert words in skill, words
