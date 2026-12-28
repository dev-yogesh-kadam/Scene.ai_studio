"""The fixes of release A's reviews (Task 21): what a page or a file may reach, what is staged, what a cancel leaves,
captions at any size, the GPU and its fallback, the library's health, the Premiere note on a mix, and the security of
the new ops. Renders only where a test says so (needs_hyperframes)."""

import asyncio
import importlib
import json

import pytest

from scene import captions, edits, hfqueue, layers, library, motion, pages, sound
from test_api import ADMIN, register
from test_film_api import item as library_item

fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.LOCK_FILE.is_file()
needs_library = pytest.mark.skipif(not fetched, reason="the library is not fetched here")
needs_hyperframes = pytest.mark.skipif(not (motion.status()["ready"] and fetched), reason="HyperFrames is not installed here")


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- S1: a voice is only a file of the staged project

@pytest.mark.parametrize("src", [r"\\host\share\v.wav", r"\Users\LUFI\v.wav", "/etc/v.wav", r"C:\Scene\v.wav", "C:/Scene/v.wav",
                                 "&#92;&#92;host&#92;share&#92;v.wav", "&bsol;&bsol;host&bsol;v.wav", "https://example.com/v.wav",
                                 "file:///C:/v.wav", "../v.wav", "assets/../v.wav", "assets\\v.wav", "assets/v.wav?x=1"])
def test_a_duck_never_reads_a_file_off_the_project(tmp_path, monkeypatch, src):
    project = tmp_path / "p"
    (project / "assets").mkdir(parents=True)
    (project / "assets" / "v.wav").write_bytes(b"RIFF")
    (tmp_path / "v.wav").write_bytes(b"RIFF")
    (project / "index.html").write_text('<audio id="vo" src="{}"></audio><audio id="bed" data-duck-under="vo"></audio>'.format(src),
                                        encoding="utf-8")

    async def never(*a, **k):
        raise AssertionError("a file off the project was read: " + str(a[0]))
    monkeypatch.setattr("scene.film.speech_runs", never)
    notes = run(sound.apply_ducks(project))
    assert notes and "not dipped" in notes[0]


def test_only_assets_of_the_project_itself_are_a_voice(tmp_path):
    project = tmp_path / "p"
    (project / "assets").mkdir(parents=True)
    (project / "assets" / "vo.wav").write_bytes(b"RIFF")
    assert sound.voice_file(project, "assets/vo.wav") == (project / "assets" / "vo.wav").resolve()
    assert sound.voice_file(project, "./assets/vo.wav") is not None
    assert sound.voice_file(project, "assets/missing.wav") is None


# ---------------------------------------------------------------- S2: the graphics card only for a pinned WebGPU item

def test_words_a_page_writer_wrote_never_turn_the_graphics_card_on(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    (project / "index.html").write_text('<div data-composition-id="main" data-requires-webgpu></div>'
                                        '<script>navigator.gpu.requestAdapter()</script>', encoding="utf-8")
    motion._stage(project, {})
    assert not motion.wants_gpu(project)


@needs_library
def test_a_users_words_in_an_item_never_turn_the_graphics_card_on(tmp_path):
    """motion_use texts may say anything plain ("navigator.gpu"): the GPU is decided from the library's own files."""
    items = library.catalogue()
    name = next(n for n, it in items.items() if library.stageable(it) and library.texts_of(it) and not motion.item_uses_gpu(it)
                and not library.is_paste(it))
    ident = library.texts_of(items[name])[0][0]
    project = tmp_path / "p"
    library.use(project, name, texts={ident: "navigator.gpu requestAdapter data-requires-webgpu"}, offered_only=False)
    (project / "index.html").write_text('<div data-composition-id="main"></div>', encoding="utf-8")
    motion._stage(project, {})
    staged = "".join(p.read_text(encoding="utf-8", errors="replace") for p in project.rglob("*.html"))
    assert "navigator.gpu" in staged and not motion.wants_gpu(project)


@needs_library
def test_a_pinned_webgpu_item_turns_it_on(tmp_path):
    gpu = next(n for n, it in library.catalogue().items() if "webgpu" in " ".join(it["tags"]).lower() and library.stageable(it))
    project = tmp_path / "p"
    library.use(project, gpu, offered_only=False)
    (project / "index.html").write_text('<div data-composition-id="main"></div>', encoding="utf-8")
    approved = motion._stage(project, {})
    assert approved and motion.gpu_items(project, approved) and motion.wants_gpu(project)


@needs_library
def test_a_webgpu_item_named_but_not_staged_as_pinned_never_turns_it_on(tmp_path):
    """library.json names a WebGPU item, but the project holds a file of its own at that item's path (so the staged
    copy isn't the pinned one): no graphics card."""
    items = library.catalogue()
    gpu = next(n for n, it in items.items() if "webgpu" in " ".join(it["tags"]).lower() and library.stageable(it))
    project = tmp_path / "p"
    library.use(project, gpu, offered_only=False)
    (project / "index.html").write_text('<div data-composition-id="main"></div>', encoding="utf-8")
    for f in items[gpu]["files"]:
        (project / f["target"]).parent.mkdir(parents=True, exist_ok=True)
        (project / f["target"]).write_text("<p>my own page</p>", encoding="utf-8")
    approved = motion._stage(project, {})
    assert not any(f["target"] in approved for f in items[gpu]["files"])
    assert not motion.gpu_items(project, approved) and not motion.wants_gpu(project)


def test_without_a_webgpu_device_a_gpu_step_fails_with_a_clear_message(tmp_path, monkeypatch):
    project = tmp_path / "p"
    project.mkdir()
    motion._GPU.add(str(project.resolve()))

    async def none(node=""):
        return False, "no WebGPU adapter"
    monkeypatch.setattr(motion, "gpu_ready", none)
    with pytest.raises(motion.MotionError, match="graphics card .WebGPU.*no WebGPU adapter"):
        run(motion._run(["node", "hyperframes.mjs", "render", str(project)], tmp_path))
    motion._GPU.discard(str(project.resolve()))


def test_without_node_the_gpu_check_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "_headless_shell", lambda: tmp_path / "chrome.exe")
    monkeypatch.setattr(motion, "node_path", lambda configured="": None)
    motion._gpu_seen.update(ok=None)
    assert run(motion.gpu_ready()) == (False, "Node.js isn't installed")
    project = tmp_path / "p"
    project.mkdir()
    motion._GPU.add(str(project.resolve()))
    with pytest.raises(motion.MotionError, match="Node.js isn't installed"):
        run(motion._run(["node", "hyperframes.mjs", "render", str(project)], tmp_path))
    motion._GPU.discard(str(project.resolve()))
    motion._gpu_seen.update(ok=None)


def test_a_blank_gpu_render_fails_clearly_and_the_probes_answer_is_kept(tmp_path, monkeypatch):
    film = lambda name, source: run(motion.media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p",
                                                         tmp_path / name)) or tmp_path / name
    flat = film("flat.mp4", "color=c=black:s=160x90:r=25:d=2")
    busy = film("busy.mp4", "testsrc=s=160x90:r=25:d=2")
    # sparse particles: a few small dots on black, moving; a dark title card: dim words on near-black
    dots = film("dots.mp4", "color=c=black:s=320x180:r=25:d=2,drawbox=x=24:y=40:w=3:h=3:color=white:t=fill,"
                            "drawbox=x=200:y=120:w=2:h=2:color=0x8080ff:t=fill")
    dark = film("dark.mp4", "color=c=0x060606:s=320x180:r=25:d=2,drawbox=x=100:y=80:w=120:h=12:color=0x1a1a1a:t=fill")
    render = lambda out, *more: run(motion._blank_output(["n", "c", "render", "p", *more, "--output", str(out)]))
    assert render(flat) is True and render(busy) is False and render(dots) is False and render(dark) is False
    assert render(flat, "--end", "2") is False                                                   # a range: never judged
    assert run(motion._blank_output(["n", "c", "snapshot", "p", "--output", str(tmp_path)])) is False   # stills: never judged
    project = tmp_path / "p"
    project.mkdir()
    motion._GPU.add(str(project.resolve()))

    async def ready(node=""):
        return True, "test"
    monkeypatch.setattr(motion, "gpu_ready", ready)
    motion._gpu_seen.update(ok=True, at=0)
    out = tmp_path / "out.mp4"
    import sys
    # as HyperFrames is called: <node> <cli> render <project> ... --output <file>; here a program that copies the flat film
    fake = tmp_path / "fake_hyperframes.py"
    fake.write_text("import shutil, sys\nshutil.copy({!r}, sys.argv[sys.argv.index('--output') + 1])\n".format(str(flat)),
                    encoding="utf-8")
    command = [sys.executable, str(fake), "render", str(project), "--output", str(out)]
    with pytest.raises(motion.MotionError, match="blank"):
        run(motion._run(command, tmp_path))
    assert motion._gpu_seen["ok"] is True   # only the probe's own failure makes it ask again
    motion._GPU.discard(str(project.resolve()))


@needs_hyperframes
def test_this_machine_has_a_webgpu_device_for_the_items_that_need_it(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENE_HF_QUEUE_DIR", str(tmp_path / "queue"))
    motion._gpu_seen.update(ok=None)
    ok, said = run(motion.gpu_ready())
    if not ok:
        pytest.skip("no WebGPU device here: " + said)
    assert said


# ---------------------------------------------------------------- S3: library.json from motion_use only; staging checks

def test_library_json_is_written_by_motion_use_only(tmp_path):
    with pytest.raises(pages.PageError, match="motion_use"):
        pages.write(tmp_path, "p/library.json", '{"items": {"india-map": {}}}')
    with pytest.raises(pages.PageError, match="motion_use"):
        pages.write(tmp_path, "p/LIBRARY.JSON", "{}")
    pages.write(tmp_path, "p/library.json", '{"items": {}}', library_file=True)


@needs_library
def test_a_hidden_a_failed_and_an_example_item_are_never_staged_for_a_user(tmp_path):
    items = library.catalogue()
    failed = next(n for n, it in items.items() if it["test"].get("status") == "fails" and it["primary"])
    example = next((n for n, it in items.items() if it["kind"] == "example" and it["primary"]), None)
    for name in [n for n in ("india-map", failed, example) if n]:
        project = tmp_path / name
        project.mkdir()
        (project / "library.json").write_text(json.dumps({"items": {name: {"title": name}}}), encoding="utf-8")
        assert library.stage_items(project) == set(), name
        assert not any(p.suffix == ".html" for p in project.rglob("*") if p.name != "library.json"), name
        assert library.stage_items(project, any_item=True), name   # the item test and the samples for the user may


# ---------------------------------------------------------------- S4: a cancel or a failure leaves no half files

class _Db:
    def __init__(self, rows):
        self.rows = rows

    def one(self, sql, params):
        return self.rows.get(params[0])


@pytest.mark.parametrize("op, settings, made_by", [
    ("captions", {"video": 1, "transcript": 2, "style": "subtitles", "place": "bottom"}, ("captions", "make")),
    ("level", {"item": 1, "loudness": -14}, ("sound", "level")),
    ("cut_pauses", {"video": 1, "transcript": 2, "longest": 0.7, "keep": 0.15}, ("sound", "cut_pauses")),
])
@pytest.mark.parametrize("ending", [asyncio.CancelledError, RuntimeError])
def test_a_cancel_or_a_failure_leaves_no_half_files(tmp_path, monkeypatch, op, settings, made_by, ending):
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "in.mp4").write_bytes(b"x")
    (folder / "t.json").write_text("{}", encoding="utf-8")

    async def half(*args, **kwargs):   # what a job had written when it was stopped
        target = next(a for a in args if hasattr(a, "suffix") and a.parent == folder and a.name.startswith(op))
        for path in (target, target.with_suffix(".m4a"), target.with_name(target.stem + "_captions.srt"),
                     target.with_name(target.stem + "_captions.vtt"), target.with_name(target.stem + "_transcript.json")):
            path.write_text("half", encoding="utf-8")
        raise ending()
    monkeypatch.setattr(importlib.import_module("scene." + made_by[0]), made_by[1], half)
    job = {"workflow": edits.FILM[op][0], "settings": settings, "user_id": 1, "id": "abcd1234"}
    db = _Db({1: {"filename": "in.mp4"}, 2: {"filename": "t.json"}})
    with pytest.raises((asyncio.CancelledError, RuntimeError)):
        run(edits.run(job, folder, db))
    assert sorted(p.name for p in folder.iterdir()) == ["in.mp4", "t.json"]


# ---------------------------------------------------------------- C1: captions of any size and rate in one render

def test_the_captions_layer_fits_any_clip_up_to_three_minutes():
    for width, height, rate in ((1080, 1920, 60), (3840, 2160, 30), (2160, 3840, 60), (1920, 1080, 25), (720, 1280, 24)):
        lw, lh, fps = captions.layer_size(width, height, rate)
        assert max(lw, lh) <= captions.LAYER_SIDE and fps <= captions.LAYER_FPS and lw % 2 == lh % 2 == 0
        assert abs(lw / lh - width / height) < 0.01
        motion.project_budget(lw, lh, captions.SECONDS_MOST, fps, False)   # never "too much for one render"


@needs_hyperframes
def test_a_60_fps_portrait_clip_gets_its_captions(tmp_path):
    """C1 at a real size: 1080x1920 at 60 fps (6 s here; 60 s took 115 s on LUFI, a 4K clip 133 s)."""
    clip = tmp_path / "clip.mp4"
    run(motion.media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=1080x1920:r=60:d=6", "-f", "lavfi", "-i",
                             "sine=frequency=330:duration=6", "-shortest", "-pix_fmt", "yuv420p", clip))
    words = {"words": [{"word": w, "start": 0.5 + i * 0.6, "end": 0.9 + i * 0.6} for i, w in enumerate("कम लेकिन बेहतर काम करो".split())]}
    made = run(captions.make(clip, json.dumps(words, ensure_ascii=False), tmp_path / "out.mp4", "highlight", "bottom",
                             work_dir=tmp_path / "w"))
    found = run(motion.media.probe(made["files"][0]))
    assert (found["width"], found["height"]) == (1080, 1920) and found["audio"] and abs(found["seconds"] - 6) < 0.2
    assert run(motion.media.frame_rate(made["files"][0])) == 60
    # the clip shows through the captions layer away from the words (its alpha kept): the top corner is the clip's colour
    corner = _pixel(made["files"][0], 1.5, tmp_path / "corner.png", (40, 40))
    assert all(abs(a - b) <= 10 for a, b in zip(corner, (0x22, 0x33, 0x44))), corner


def _pixel(video, at, png, xy):
    from PIL import Image
    run(motion.media._ffmpeg("-loglevel", "error", "-ss", str(at), "-i", video, "-frames:v", "1", png))
    with Image.open(png) as im:
        return im.convert("RGB").getpixel(xy)


def _clip(path, size, extra=(), audio="aac", seconds=3):
    """A test clip: a flat colour of `size` with a tone, its sound in `audio`, made by ffmpeg."""
    run(motion.media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x223344:s={}:r=25:d={}".format(size, seconds),
                             "-f", "lavfi", "-i", "sine=frequency=330:duration={}".format(seconds), "-shortest",
                             "-c:v", "libx264", "-pix_fmt", "yuv444p" if "x" in size and any(int(v) % 2 for v in size.split("x")) else "yuv420p",
                             "-c:a", audio, *extra, path))
    return path


WORDS = json.dumps({"words": [{"word": w, "start": 0.3 + i * 0.5, "end": 0.7 + i * 0.5} for i, w in enumerate("कम लेकिन बेहतर".split())]},
                   ensure_ascii=False)


@pytest.mark.parametrize("size", ["1081x1920", "886x1920"])
@pytest.mark.parametrize("style", ["subtitles", "highlight"])
def test_odd_sized_clips_get_captions(tmp_path, size, style):
    if style != "subtitles" and not (motion.status()["ready"] and fetched):
        pytest.skip("HyperFrames is not installed here")
    clip = _clip(tmp_path / "odd.mp4", size)
    made = run(captions.make(clip, WORDS, tmp_path / "out.mp4", style, "bottom", work_dir=tmp_path / "w"))
    found = run(motion.media.probe(made["files"][0]))
    w, h = (int(v) for v in size.split("x"))
    assert (found["width"], found["height"]) == (w // 2 * 2, h // 2 * 2)


@pytest.mark.parametrize("style", ["subtitles", "highlight"])
def test_a_phone_clip_stored_on_its_side_gets_captions_the_way_it_plays(tmp_path, style):
    if style != "subtitles" and not (motion.status()["ready"] and fetched):
        pytest.skip("HyperFrames is not installed here")
    flat = _clip(tmp_path / "flat.mp4", "640x360")
    turned = tmp_path / "turned.mp4"
    run(motion.media._ffmpeg("-loglevel", "error", "-display_rotation:v:0", "-90", "-i", flat, "-c", "copy", turned))
    said = run(motion.media.probe(turned))
    assert (said["width"], said["height"], said["display_width"], said["display_height"]) == (640, 360, 360, 640)
    made = run(captions.make(turned, WORDS, tmp_path / "out.mp4", style, "auto", work_dir=tmp_path / "w"))
    found = run(motion.media.probe(made["files"][0]))
    assert (found["display_width"], found["display_height"]) == (360, 640)


@pytest.mark.parametrize("style", ["subtitles", "highlight"])
def test_an_anamorphic_clip_keeps_its_shape_and_every_sound_track_fits_the_mp4(tmp_path, style):
    if style != "subtitles" and not (motion.status()["ready"] and fetched):
        pytest.skip("HyperFrames is not installed here")
    clip = tmp_path / "anamorphic.mkv"
    run(motion.media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=720x576:r=25:d=3", "-f", "lavfi", "-i",
                             "sine=d=3", "-f", "lavfi", "-i", "sine=f=500:d=3", "-map", "0", "-map", "1", "-map", "2", "-shortest",
                             "-vf", "setsar=16/11", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a:0", "aac", "-c:a:1", "libvorbis", clip))
    said = run(motion.media.probe(clip))
    assert said["audio_codecs"] == ["aac", "vorbis"] and said["display_width"] == 1047
    made = run(captions.make(clip, WORDS, tmp_path / "out.mp4", style, "bottom", work_dir=tmp_path / "w"))
    found = run(motion.media.probe(made["files"][0]))
    assert abs(found["display_width"] / found["display_height"] - 1047 / 576) < 0.01   # it plays as wide as it did
    assert found["audio_codecs"] and set(found["audio_codecs"]) == {"aac"}


@pytest.mark.parametrize("style", ["subtitles", "highlight"])
def test_a_sound_an_mp4_cant_hold_is_made_aac(tmp_path, style):
    if style != "subtitles" and not (motion.status()["ready"] and fetched):
        pytest.skip("HyperFrames is not installed here")
    clip = _clip(tmp_path / "vorbis.mkv", "320x180", audio="libvorbis")
    assert run(motion.media.probe(clip))["audio_codec"] == "vorbis"
    made = run(captions.make(clip, WORDS, tmp_path / "out.mp4", style, "bottom", work_dir=tmp_path / "w"))
    assert run(motion.media.probe(made["files"][0]))["audio_codec"] == "aac"


# ---------------------------------------------------------------- C2, C8: words

def test_fixes_keep_vowel_signs_apart():
    assert captions._key("टाटा") != captions._key("टूटा")
    fixed, n = captions.apply_fixes([{"text": "टूटा", "start": 0, "end": 1}], captions.check_fixes({"टाटा": "टाटा मोटर्स"}))
    assert n == 0 and fixed[0]["text"] == "टूटा"
    assert captions._key("ओर्ग।") == captions._key("ओर्ग") and captions._key("LibriVox.org,") == "librivoxorg"


def test_urdu_letters_are_caught_by_the_letters_themselves():
    said = json.dumps({"language": "hi", "words": [{"word": w, "start": i, "end": i + 0.5} for i, w in enumerate("ایک جلائے بیاری بہن".split())]},
                      ensure_ascii=False)
    assert "Urdu" in captions.language_problem(said)


def test_a_word_inside_a_cut_is_kept_at_its_edge():
    words = [{"text": "a", "start": 0.4, "end": 0.9}, {"text": "b", "start": 1.0, "end": 1.6}, {"text": "lost", "start": 2.5, "end": 2.8},
             {"text": "c", "start": 4.0, "end": 4.3}]
    spans = sound.keep_spans([w for w in words if w["text"] != "lost"], 6.0)
    moved, _ = sound.moved(words, spans)
    assert [w["word"] for w in moved] == ["a", "b", "lost", "c"] and moved[2]["start"] == 1.75


# ---------------------------------------------------------------- C3: the Premiere package says what its tracks miss

def test_a_mixed_film_says_its_separate_tracks_have_no_mix(tmp_path):
    (tmp_path / "index.html").write_text('<audio id="m" src="assets/m.mp3" data-duck-under="vo"></audio>', encoding="utf-8")
    sound_row = {"kind": "audio", "src": "assets/m.mp3"}
    notes = run(layers._honest([sound_row], {}, "assets/", tmp_path))
    assert layers.MIX_NOTE in notes
    (tmp_path / "index.html").write_text('<audio id="m" src="assets/m.mp3"></audio>', encoding="utf-8")
    assert layers.MIX_NOTE not in run(layers._honest([sound_row], {}, "assets/", tmp_path))


# ---------------------------------------------------------------- C4: waiting is not holding

def test_a_turn_says_when_it_was_taken(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENE_HF_QUEUE_DIR", str(tmp_path / "q"))

    async def take():
        async with hfqueue.turn("t"):
            return json.loads((tmp_path / "q" / hfqueue.INFO).read_text(encoding="utf-8"))
    import time
    before = time.time()
    assert run(take())["since"] >= before


# ---------------------------------------------------------------- C6: the library's health

def test_a_missing_library_is_said_and_motion_find_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "REGISTRY_DIR", tmp_path / "nowhere")
    said = library.health()
    assert not said["ready"] and "fetch_motion_library.py" in said["detail"] and "registry" in said["detail"]
    assert motion.status()["library"]["ready"] is False


@needs_library
def test_the_library_here_is_whole():
    assert library.health() == {"ready": True, "detail": ""}


# ---------------------------------------------------------------- C7: a paste item's markup is sent to the writer once

@needs_library
def test_a_paste_items_markup_already_in_the_pages_is_not_sent_again(tmp_path, monkeypatch):
    paste = next(n for n, it in library.catalogue().items() if library.is_paste(it) and len(it["primary"]["source"].read_text(encoding="utf-8")) > 200)
    item = library.catalogue()[paste]
    monkeypatch.setitem(item, "test", {"status": "works"})
    library.use(tmp_path, paste, offered_only=False)
    first = library.writer_part(tmp_path)
    assert "```html" in first
    (tmp_path / "index.html").write_text("<body>" + item["primary"]["source"].read_text(encoding="utf-8") + "</body>", encoding="utf-8")
    again = library.writer_part(tmp_path)
    assert "```html" not in again and "already in the project's pages" in again


# ---------------------------------------------------------------- security of the new ops and tools

def _row(client, user, kind, filename, text=None):
    folder = client.app.state.outputs.folder(user["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_text(text or "{}", encoding="utf-8")
    return client.app.state.db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
                                   "VALUES (?, 'upload/file', ?, ?, ?, '{}', '{}', 1)", (user["id"], kind, filename, filename))


def test_level_and_cut_pauses_never_take_another_users_items(client):
    owner = register(client)
    clip = library_item(client, owner, "Clip", "video", "c.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=64x64:r=24:d=1", "-pix_fmt", "yuv420p"])
    words = _row(client, owner, "text", "w.json", json.dumps({"words": [{"word": "a", "start": 0, "end": 0.5}]}))
    register(client, email="someone@example.com")
    post = lambda **body: client.post("/api/edit/film", json=body)
    assert post(op="level", item=clip).status_code == 404
    assert post(op="cut_pauses", video=clip, transcript=words).status_code == 404
    assert post(op="captions", video=clip, transcript=words).status_code == 404


def test_the_agent_cannot_reach_another_modules_beats_hidden_items_or_write_library_json(client, monkeypatch):
    from test_agent_shots import hosted
    me = register(client)
    here = client.post("/api/projects", json={"name": "Here"}).json()["id"]
    there = client.post("/api/projects", json={"name": "There"}).json()["id"]
    beats = _row(client, me, "text", "beats.json", json.dumps({"tempo": 120, "beats": [0.5, 1.0]}))
    client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (there, beats))
    other = register(client, email="other2@example.com")
    theirs = _row(client, other, "text", "b2.json", json.dumps({"tempo": 120, "beats": [0.5]}))
    client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    seen = hosted(monkeypatch, client,
                  {"tool": "motion_use", "project": "p", "item": "beat-pulse-background", "more": {"beats_from": beats}},
                  {"tool": "motion_use", "project": "p", "item": "beat-pulse-background", "more": {"beats_from": theirs}},
                  {"tool": "page_write", "path": "p/library.json", "value": '{"items": {"india-map": {}}}'},
                  {"tool": "look", "op": "see", "library": "india-map"},
                  {"tool": "finish", "reply": "Done.", "steps": []})
    client.post("/api/agent/plan", json={"instruction": "a beat background", "project_id": here})
    told = [m["content"] for m in seen[-1] if m["role"] == "user" and m["content"].startswith("Result of ")]
    assert "beats result" in told[0] and "beats result" in told[1]     # another module's, another user's: not found
    assert "motion_use" in told[2]                                     # library.json: only motion_use writes it
    assert "no such item" in told[3]                                   # the India map is held back


# ---------------------------------------------------------------- nothing is downloaded during a render

CDN_GSAP = "https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"


def test_every_staged_page_names_no_web_and_what_cant_be_localised_is_refused(tmp_path):
    project = tmp_path / "p"
    (project / "compositions").mkdir(parents=True)
    (project / "index.html").write_text('<script src="{}"></script><div data-composition-id="main"></div>'.format(CDN_GSAP),
                                        encoding="utf-8")
    (project / "compositions" / "one.html").write_text(
        '<template><script src="{}"></script><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">'
        '<div id="one"></div></template>'.format(CDN_GSAP), encoding="utf-8")
    assert len(motion.web_links(project)) == 3               # every link to the web, a font site's too (Part 4)
    motion.offline_check(project)                            # localised: GSAP and Inter from the copies here
    assert motion.web_links(project) == [] and (project / "lib" / "gsap" / "gsap.min.js").is_file()
    for bad in ('<img src="https://example.com/x.png">', '<script type="module">import x from "https://esm.sh/x";</script>',
                '<style>@import url("https://example.com/x.css");</style>', '<video src="//example.com/v.mp4"></video>',
                '<link rel="stylesheet" href="https://example.com/x.css">', '<style>.a{background:url(https://example.com/b.png)}</style>'):
        (project / "compositions" / "two.html").write_text("<template>{}</template>".format(bad), encoding="utf-8")
        with pytest.raises(motion.MotionError, match="load from the web"):
            motion.offline_check(project)


def test_the_guard_stops_a_hyperframes_step_before_it_starts(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    (project / "index.html").write_text('<img src="https://example.com/x.png"><div data-composition-id="main"></div>', encoding="utf-8")
    import sys
    started = tmp_path / "started"
    fake = tmp_path / "fake.py"
    fake.write_text("open({!r}, 'w').write('x')".format(str(started)), encoding="utf-8")
    with pytest.raises(motion.MotionError, match="load from the web"):
        run(motion._run([sys.executable, str(fake), "render", str(project)], tmp_path))
    assert not started.exists()


def test_a_page_films_layers_are_staged_with_its_cdn_links_localised(tmp_path):
    from test_premiere_layers import PAGE
    clip = tmp_path / "a.mp4"
    run(motion.media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=24:d=1", "-pix_fmt", "yuv420p", clip))

    async def lookup(item_id):
        return {"path": clip, "name": "a.mp4"}
    base = {"settings": {"html": PAGE.replace("__STYLE__", ""), "media": [{"name": "a.mp4", "item": 1}]}}
    project = run(layers.stage(base, lookup, tmp_path / "w", None))[0]
    assert CDN_GSAP in PAGE and motion.web_links(project) == []
    assert "lib/gsap/gsap.min.js" in (project / "index.html").read_text(encoding="utf-8")


@needs_hyperframes
def test_renders_need_no_network(tmp_path, monkeypatch):
    """With every download from HyperFrames' Node.js sent to a dead proxy (Chrome reaches nothing but the page's folder:
    its policy), a page naming GSAP on its CDN and a project mounting a library item still render."""
    import subprocess
    import sys
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("NODE_USE_ENV_PROXY", "1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    cut_off = subprocess.run([motion.node_path(), "-e", "fetch('https://cdn.jsdelivr.net/npm/gsap').then(() => process.exit(0), "
                                                        "() => process.exit(3))"], capture_output=True, timeout=60)
    assert cut_off.returncode == 3, "the dead proxy didn't stop Node's downloads: this test would prove nothing"
    page = ('<!doctype html><html><head><script src="{}"></script></head><body><div id="root" data-composition-id="main" '
            'data-start="0" data-width="320" data-height="180" data-duration="1" style="width:320px;height:180px;background:#123">'
            '<div id="t" class="clip" data-start="0" data-duration="1" data-track-index="1" style="color:#fff;font-size:30px">'
            'नमस्ते offline</div></div><script>window.__timelines={{}};window.__timelines["main"]=gsap.timeline({{paused:true}})'
            '.from("#t",{{opacity:0,duration:0.5}},0);</script></body></html>').format(CDN_GSAP)
    made = run(motion.render_page(page, 320, 180, 1, tmp_path / "page.mp4", work_dir=tmp_path / "w1"))
    assert made["seconds"] > 0.5
    project = tmp_path / "proj"
    library.use(project, "bar-chart-race", {"title": "Offline"}, duration=2, offered_only=False)
    mount = json.loads((project / "library.json").read_text(encoding="utf-8"))["items"]["bar-chart-race"]["mounts"][0]
    (project / "index.html").write_text(
        '<!doctype html><html><head><script src="{}"></script></head><body><div id="root" data-composition-id="main" '
        'data-start="0" data-width="1920" data-height="1080" data-duration="2">{}</div><script>window.__timelines={{}};'
        'window.__timelines["main"]=gsap.timeline({{paused:true}});</script></body></html>'.format(CDN_GSAP, mount), encoding="utf-8")
    made = run(motion.render_project(project, tmp_path / "item.mp4", review=False, work_dir=tmp_path / "w2", any_item=True))
    assert made["files"][0].is_file()
