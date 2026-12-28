"""Sound (Task 21 Part 3, sound.py): HyperFrames' mix attributes checked before a render, music dipped under a voice
from the voice's own sound, one clip levelled, long pauses cut with the transcript moved along, beat items fed the
music's beats."""

import asyncio
import html
import json
import re
import shutil
import subprocess

import pytest

from scene import media, motion, sound
from test_api import after, register
from test_film_api import item as library_item


def run(coro):
    return asyncio.run(coro)


def chain(*nodes):
    return html.escape(json.dumps({"version": 1, "nodes": list(nodes)}), quote=True)


def lanes(*lane):
    return html.escape(json.dumps({"version": 1, "lanes": list(lane)}), quote=True)


GOOD = ('<audio id="vo" src="assets/vo.wav" data-start="0" data-duration="6" data-track-index="2" '
        'data-fx-chain="{}" data-automation="{}"></audio>').format(
    chain({"type": "highpass", "id": "hp", "params": {"frequency": 80}},
          {"type": "peaking", "id": "clarity", "label": "Clarity", "params": {"frequency": 3000, "gain": 2.5, "q": 1}},
          {"type": "compressor", "id": "comp", "params": {"threshold": -18, "ratio": 3}},
          {"type": "reverb", "id": "room", "params": {"size": 0.3, "wet": 0.2}},
          {"type": "pitchshift", "id": "pitch", "params": {"semitones": -2}},
          {"type": "limiter", "id": "lim", "params": {"limit": -1}}),
    lanes({"target": "volume", "points": [{"t": 0, "v": 1}, {"t": 2, "v": 0.4}]},
          {"target": "fx.clarity.gain", "points": [{"t": 0, "v": 0}, {"t": 3, "v": 4}]}))


# ---------------------------------------------------------------- the check

def test_a_good_mix_passes_and_single_quoted_json_is_read_too():
    assert sound.check(GOOD) == []
    single = """<audio id="m" data-fx-chain='{"version":1,"nodes":[{"type":"gate","id":"g","params":{"threshold":-40}}]}'></audio>"""
    assert sound.check(single) == []


@pytest.mark.parametrize("tag, said", [
    ('<audio id="a" data-fx-chain="{nope"></audio>', "not valid JSON"),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "autotune"})), "no effect type"),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "gain", "params": {"gain": 40}})), "goes from -60 to 12"),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "reverb", "params": {"room": 1}})), 'no parameter "room"'),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "highpass", "params": {"poles": "4"}})), "poles is one of"),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "gain", "id": "x"}, {"type": "gain", "id": "x"})), "two effects"),
    ('<audio id="a" data-fx-chain="{}"></audio>'.format(chain({"type": "gain", "fromCarve": True})), "only the carve"),
    ('<audio id="a" data-automation="{}"></audio>'.format(lanes({"target": "fx.eq.gain", "points": [{"t": 0, "v": 1}]})),
     "doesn't have"),
    ('<audio id="a" data-fx-chain="{}" data-automation="{}"></audio>'.format(
        chain({"type": "compressor", "id": "c"}), lanes({"target": "fx.c.threshold", "points": [{"t": 0, "v": -20}]})), "can't be moved"),
    ('<audio id="a" data-automation="{}"></audio>'.format(lanes({"target": "volume", "points": [{"t": 0, "v": 9}]})), "goes from 0 to 3.98"),
    ('<audio id="a" data-automation="{}"></audio>'.format(lanes({"target": "pan", "points": [{"t": 0, "v": 1}]})), "volume, rate or fx"),
    ('<audio id="a" data-automation="{}"></audio>'.format(lanes({"target": "volume", "points": [{"t": i, "v": 1} for i in range(600)]})),
     "at most 512"),
    ('<audio id="a" data-volume="5"></audio>', "data-volume"),
    ('<audio id="bed" data-duck-under="voice"></audio>', "no element of this page"),
])
def test_a_mix_hyperframes_cannot_read_is_refused_with_what_is_wrong(tag, said):
    problems = sound.check(tag)
    assert problems and any(said in p for p in problems), problems
    assert problems[0].startswith("index.html <audio")


def test_the_check_runs_before_a_page_or_a_project_is_rendered(tmp_path):
    page = ('<!doctype html><html><head></head><body><div data-composition-id="main" data-width="320" data-height="180" '
            'data-duration="2"><audio id="m" src="m.wav" data-fx-chain="{nope"></audio></div><script>window.__timelines={};'
            'window.__timelines["main"]=null;</script></body></html>')
    with pytest.raises(motion.MotionError, match="data-fx-chain is not valid JSON"):
        motion.check_page(page, 320, 180, 2, ["m.wav"])
    (tmp_path / "index.html").write_text(page.replace('src="m.wav"', 'src="assets/m.wav"'), encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "m.wav").write_bytes(b"")
    with pytest.raises(motion.MotionError, match="data-fx-chain"):
        motion.check_project(tmp_path, set())


@pytest.mark.skipif(not motion.CLI.is_file() or not shutil.which("node"), reason="HyperFrames is not installed here")
def test_the_effects_table_is_the_installed_hyperframes_own():
    """sound.EFFECTS against HF_AUDIO_FX of the HyperFrames installed (0.9.22): an upgrade that changes them fails here."""
    chunk = next(p for p in (motion.CLI.parent.parent / "dist").glob("chunk-*.js") if "var HF_AUDIO_FX = [" in p.read_text(encoding="utf-8", errors="ignore"))
    script = ("const t=require('fs').readFileSync(process.argv[1],'utf8').split('\\n');"
              "const a=t.findIndex(l=>l.startsWith('var freq ='));const b=t.findIndex(l=>l.startsWith('var BY_ID = new Map(HF_AUDIO_FX'));"
              "const fx=eval(t.slice(a,b).join('\\n')+'\\nHF_AUDIO_FX');"
              "console.log(JSON.stringify(fx.map(d=>[d.id,d.params.map(p=>p.kind==='enum'?[p.key,'enum',p.options.map(o=>o.value)]:[p.key,p.min,p.max,!!p.automatable])])))")
    said = json.loads(subprocess.run(["node", "-e", script, str(chunk)], capture_output=True, text=True, check=True).stdout)
    theirs = {kind: {p[0]: (("enum", tuple(p[2])) if p[1] == "enum" else (p[1], p[2], p[3])) for p in params} for kind, params in said}
    assert theirs == sound.EFFECTS


# ---------------------------------------------------------------- music under a voice

def test_the_bed_dips_under_each_run_of_the_voice_and_comes_back():
    lane = json.loads(sound.duck_lane([[2, 4], [4.4, 5], [8, 9]], bed_start=1, bed_length=10))["lanes"][0]
    assert lane["target"] == "volume"
    points = [(p["t"], p["v"]) for p in lane["points"]]
    assert points[0] == (0, 1)
    assert (0.75, 1) in points and (1.0, 0.35) in points        # down by the voice's start (2 s of the film is 1 s of the bed)
    assert (4.0, 0.35) in points and (4.5, 1) in points          # 4.4-5 joined to the first run; back up 0.5 s after
    assert (7.0, 0.35) in points and (8.5, 1) in points
    assert all(a["t"] < b["t"] for a, b in zip(lane["points"], lane["points"][1:]))
    assert sound.duck_lane([[20, 22]], 0, 10) is None            # the voice never plays over the bed


def test_the_studio_writes_the_dips_from_the_voices_own_sound(tmp_path):
    project = tmp_path / "p"
    (project / "assets").mkdir(parents=True)
    run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i",
                      "aevalsrc='0.6*sin(2*PI*300*t)*(between(t,1,2.2)+between(t,4,5))':s=16000:d=6", project / "assets" / "vo.wav"))
    (project / "index.html").write_text(
        '<div data-composition-id="main"><audio id="vo" src="assets/vo.wav" data-start="2" data-duration="6"></audio>'
        '<audio id="bed" src="assets/music.mp3" data-start="0" data-duration="10" data-duck-under="vo" data-duck-level="0.3"></audio></div>',
        encoding="utf-8")
    notes = run(sound.apply_ducks(project))
    page = (project / "index.html").read_text(encoding="utf-8")
    assert "data-duck-under" not in page and notes and "dips to 0.3" in notes[0]
    found = re.search(r'id="bed"[^>]*data-automation="([^"]*)"', page)
    points = json.loads(html.unescape(found.group(1)))["lanes"][0]["points"]
    lows = [p["t"] for p in points if p["v"] == 0.3]
    assert abs(lows[0] - 3.0) < 0.1 and abs(lows[-1] - 7.0) < 0.15    # the voice speaks at 1-2.2 and 4-5 of its file, from 2 s
    assert sound.check(page) == []


# ---------------------------------------------------------------- beats for library items

def test_beat_items_take_the_musics_beats_inside_their_span():
    item = {"variables": [{"id": "beats", "type": "string"}, {"id": "interval", "type": "number", "min": 0.2, "max": 2},
                          {"id": "accent", "type": "enum"}]}
    found = {"tempo": 120.0, "beats": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5]}
    assert sound.beats_values(item, found, start=1.0, duration=2) == {"beats": "0,0.5,1,1.5", "interval": 0.5}
    assert sound.beats_values({"variables": [{"id": "title", "type": "string"}]}, found) == {}


# ---------------------------------------------------------------- the ops: long pauses, loudness

WORDS = {"language": "hi", "words": [{"word": "नमस्ते", "start": 0.4, "end": 0.9}, {"word": "दोस्तों", "start": 1.0, "end": 1.6},
                                     {"word": "आज", "start": 4.0, "end": 4.3}, {"word": "बात", "start": 4.4, "end": 4.9}]}


def test_long_pauses_are_found_and_the_words_move_with_the_cut():
    words = [{"text": w["word"], "start": w["start"], "end": w["end"]} for w in WORDS["words"]]
    spans = sound.keep_spans(words, 6.0, longest=0.7, keep=0.15)
    assert spans == [[0.0, 1.75], [3.85, 5.05]]                  # 1.6-4.0 and 4.9-6.0 cut, 0.15 s kept each side
    moved, length = sound.moved(words, spans)
    assert length == pytest.approx(2.95)
    assert [w["start"] for w in moved] == [0.4, 1.0, 1.9, 2.3]


def test_cut_pauses_and_level_are_film_operations_with_their_files(client):
    me = register(client)
    clip = library_item(client, me, "Interview", "video", "talk.mp4",
                        ["-f", "lavfi", "-i", "color=c=0x445566:s=160x90:r=25:d=6", "-f", "lavfi", "-i",
                         "aevalsrc='0.3*sin(2*PI*220*t)*(between(t,0.4,1.6)+between(t,4,4.9))':s=48000:d=6", "-shortest", "-pix_fmt", "yuv420p"])
    folder = client.app.state.outputs.folder(me["id"])
    (folder / "talk.json").write_text(json.dumps(WORDS, ensure_ascii=False), encoding="utf-8")
    transcript = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'upload/file', 'text', 'Transcript', 'talk.json', '{}', '{}', 1)", (me["id"],))
    post = lambda **body: client.post("/api/edit/film", json=body)
    assert post(op="cut_pauses", video=clip, transcript=transcript, longest=0.5, keep=0.3).status_code == 400
    assert post(op="level", item=clip, loudness=-10).status_code == 400
    response = post(op="cut_pauses", video=clip, transcript=transcript)
    job = after(client, response.json()["job"])
    assert job["status"] == "done", job["error"]
    made = [i for i in client.get("/api/library").json()["items"] if i["job_id"] == job["id"]]
    video = next(i for i in made if i["kind"] == "video")
    assert video["context"]["duration"] == pytest.approx(2.9, abs=0.15) and video["context"]["cut_seconds"] > 3
    moved = json.loads(next((folder / i["filename"]).read_text(encoding="utf-8") for i in made if i["filename"].endswith(".json")))
    assert [w["start"] for w in moved["words"]] == [0.4, 1.0, 1.9, 2.3]
    assert any(i["filename"].endswith(".srt") for i in made) and any(i["filename"].endswith(".vtt") for i in made)
    levelled = after(client, post(op="level", item=video["id"], loudness=-16).json()["job"])
    assert levelled["status"] == "done", levelled["error"]
    out = next(i for i in client.get("/api/library").json()["items"] if i["job_id"] == levelled["id"])
    said = run(media._ffmpeg("-i", folder / out["filename"], "-af", "ebur128", "-f", "null", "-", check=False))
    loudness = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", said)[-1])
    assert out["kind"] == "video" and abs(loudness + 16) < 2
