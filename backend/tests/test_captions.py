"""Captions on a clip (captions.py, the film tool's captions op): a transcription's words and times, fixed words, groups,
SRT and VTT, a caption item's page made from the pinned file with the words as data, the safe area, and the place
chosen off faces and words. Task 21 Part 2."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from scene import captions, faces, film, library, motion
from test_api import after, register
from test_film_api import item as library_item

ready = motion.status()["ready"]
fetched = (library.REGISTRY_DIR / "registry.json").is_file() and library.LOCK_FILE.is_file() and library.VENDOR_DIR.is_dir()
needs_library = pytest.mark.skipif(not fetched, reason="the library is not fetched here (scripts/fetch_motion_library.py)")
needs_hyperframes = pytest.mark.skipif(not (ready and fetched), reason="HyperFrames or the library is not installed here")
FACE = Path(__file__).parent / "fixtures" / "face_tagore_1909.jpg"   # Rabindranath Tagore, 1909: public domain (Wikimedia Commons)

# As the Transcribe workflow (SceneTranscribe on the ComfyUI server) writes it: one top-level list of words.
HINDI = {"language": "hi", "segments": [{"start": 0.84, "end": 6.0, "speaker": "SPEAKER_00", "text": "पंचतंत्र का खंड साथ ..."}],
         "words": [{"start": 0.841, "end": 1.402, "word": "पंचतंत्र"}, {"start": 1.622, "end": 1.722, "word": "का"},
                   {"start": 1.842, "end": 2.143, "word": "खंड"}, {"start": 2.383, "end": 2.643, "word": "साथ"},
                   {"start": 3.044, "end": 3.184, "word": "यह"}, {"start": 3.364, "end": 3.485, "word": "एक"},
                   {"start": 3.745, "end": 4.286, "word": "लिब्रवॉक्स"}, {"start": 4.406, "end": 4.526, "word": "डॉट"},
                   {"start": 4.626, "end": 5.067, "word": "ओर्ग।"}, {"start": None, "end": None, "word": "2026"},
                   {"start": 5.768, "end": 6.008, "word": "सभी"}]}


def words():
    return captions.words_of(json.dumps(HINDI, ensure_ascii=False))


# ---------------------------------------------------------------- words, fixes, groups

def test_words_come_from_the_transcribe_workflows_json_and_untimed_words_get_their_neighbours_time():
    found = words()
    assert [w["text"] for w in found][:3] == ["पंचतंत्र", "का", "खंड"]
    number = found[9]
    assert number["text"] == "2026" and 5.067 <= number["start"] <= number["end"] <= 5.768
    assert all(a["start"] <= b["start"] for a, b in zip(found, found[1:]))
    # WhisperX's own shape: words inside each segment
    nested = {"segments": [{"start": 0, "end": 1, "text": "a b", "words": [{"word": "a", "start": 0.1, "end": 0.3}, {"word": "b", "start": 0.4, "end": 0.6}]}]}
    assert [w["text"] for w in captions.words_of(json.dumps(nested))] == ["a", "b"]


def test_a_transcript_without_word_times_is_refused_with_what_to_do():
    with pytest.raises(captions.CaptionError, match="Transcribe"):
        captions.words_of(json.dumps({"segments": [{"start": 0, "end": 2, "text": "no words here"}]}))
    with pytest.raises(captions.CaptionError):
        captions.words_of("not json")


def test_film_words_for_reads_the_transcribe_workflows_top_level_words():
    lines = film.words_for([{"start": 0.0, "end": 3.0, "text": "x"}], json.dumps(HINDI, ensure_ascii=False))
    assert [w["word"] for w in lines[0]["words"]] == ["पंचतंत्र", "का", "खंड", "साथ"]


def test_fixed_words_keep_the_time_of_what_was_heard_without_transcribing_again():
    fixed, done = captions.apply_fixes(words(), captions.check_fixes({"लिब्रवॉक्स डॉट ओर्ग": "LibriVox.org", "साथ": "सात"}))
    texts = [w["text"] for w in fixed]
    assert "LibriVox.org।" in texts and "सात" in texts and done == 2   # the danda after the run is kept
    at = texts.index("LibriVox.org।")
    assert (fixed[at]["start"], fixed[at]["end"]) == (3.745, 5.067)
    two, _ = captions.apply_fixes(words(), captions.check_fixes({"खंड": "भाग सात"}))
    assert [w["text"] for w in two][2:4] == ["भाग", "सात"] and two[2]["start"] == 1.842 and two[3]["end"] == 2.143


@pytest.mark.parametrize("fixes", [{"a": "<b>x</b>"}, {"a": "&lt;"}, {"a": ""}, {str(i): "x" for i in range(41)}, ["a"], {"a": 3}])
def test_a_fix_that_is_not_plain_words_is_refused(fixes):
    with pytest.raises(captions.CaptionError):
        captions.check_fixes(fixes)


def test_groups_break_at_a_pause_a_danda_and_their_size_and_hold_until_the_next():
    found = captions.groups(words(), most=4)
    texts = [" ".join(w["text"] for w in words()[g["first"]:g["last"] + 1]) for g in found]
    assert texts[0] == "पंचतंत्र का खंड साथ"                  # four words
    ends = [t for t in texts if t.endswith("ओर्ग।")]
    assert ends and texts[texts.index(ends[0]) + 1].startswith("2026")   # a danda ends a group
    assert all(len(t.split()) <= 4 for t in texts)
    for g, nxt in zip(found, found[1:]):
        assert g["end"] <= nxt["start"]
    assert captions._letters("पंचतंत्र") == 5                    # whole syllables: vowel signs and viramas are no letters


def test_srt_and_vtt():
    cue_list = captions.cues(words(), captions.groups(words()))
    srt, vtt = captions.srt(cue_list), captions.vtt(cue_list)
    assert srt.startswith("1\n00:00:00,841 --> 00:00:") and "पंचतंत्र का खंड साथ" in srt
    assert vtt.startswith("WEBVTT\n\n1\n00:00:00.841 --> ")
    assert srt.count("-->") == vtt.count("-->") == len(cue_list)


# ---------------------------------------------------------------- the item's page

@needs_library
@pytest.mark.parametrize("style", list(captions.STYLES))
def test_every_caption_style_gets_the_transcripts_words_as_data(style):
    it = library.catalogue()[captions.STYLES[style][0]]
    for size in ((1920, 1080), (1080, 1920), (1080, 1080)):
        target, page = library.variant_page(it, {"captions": {"style": style, "words": words(), "seconds": 12.5, "size": list(size)}})
        assert "-captions-" in target
        assert 'text: "Every"' not in page and '{ text: "great"' not in page   # the demo's words are gone
        assert "पंचतंत्र" in page and "12.5" in page
        if size != (1920, 1080):
            assert not re.search(r"(?<![\d.])1920(?![\d.])", page.split("<body", 1)[1])


@needs_library
def test_words_never_leave_the_script_and_the_style_must_be_the_items_own():
    it = library.catalogue()["caption-highlight"]
    bad = [{"text": "</script><script>alert(1)</script>", "start": 0, "end": 1}]
    with pytest.raises(library.LibraryError):
        library.variant_page(it, {"captions": {"style": "highlight", "words": bad, "seconds": 2, "size": [1920, 1080]}})
    with pytest.raises(library.LibraryError):   # another item's style on this item
        library.variant_page(it, {"captions": {"style": "pill-karaoke", "words": words(), "seconds": 2, "size": [1920, 1080]}})
    _, page = library.variant_page(it, {"captions": {"style": "highlight", "words": [{"text": "a" + chr(0x2028) + "b", "start": 0, "end": 1}],
                                                     "seconds": 2, "size": [1920, 1080]}})
    assert chr(0x2028) not in page and "\\u2028" in page


@needs_library
def test_the_caption_page_is_staged_as_an_approved_library_file(tmp_path):
    it = library.catalogue()["caption-pill-karaoke"]
    files = captions.project_files("pill-karaoke", it, words(), 6.0, 1080, 1920, "bottom", "clip.mp4")
    project = tmp_path / "p"
    project.mkdir()
    for name, text in files.items():
        (project / name).write_text(text, encoding="utf-8")
    approved = library.stage_items(project)
    page = next(p for p in approved if "-captions-" in p)
    assert (project / page).is_file() and "पंचतंत्र" in (project / page).read_text(encoding="utf-8")
    assert 'data-composition-src="{}"'.format(page) in files["index.html"]
    assert 'muted' in files["index.html"]   # the clip's own sound goes back after the render, as it was


# ---------------------------------------------------------------- the safe area and the place

def test_the_place_keeps_inside_the_safe_area_of_each_shape():
    wide, tall = captions.safe_area(1920, 1080), captions.safe_area(1080, 1920)
    assert 0.05 * 1080 < wide["top"] < wide["middle"] < wide["bottom"] < 0.9 * 1080
    assert tall["bottom"] <= 0.75 * 1920 and tall["top"] >= 0.15 * 1920   # clear of the phone apps' buttons and words
    vw, vh, scale = captions.frame_for(1080, 1920)
    assert (vw, round(scale, 2)) == (1200, 0.9)
    for name in captions.ITEM_Y:   # the item's words, moved to the place, land on it
        y = captions.item_y(name, vh) * scale + (tall["bottom"] - captions.item_y(name, vh) * scale)
        assert y == tall["bottom"]


def test_auto_keeps_the_words_off_faces_and_nearest_the_safe_bottom():
    # no face: the bottom place of the safe area
    assert captions.choose_y(1080, 1920, [])[0] == pytest.approx(0.71)
    # a face (with its chin and beard) from 20 % to 74 % of a portrait frame: just below it, still in the safe area
    y, why = captions.choose_y(1080, 1920, [(0.2, 0.74)])
    assert y - captions.HALF_BAND >= 0.74 and y <= 0.80 and "face" in why
    # a face over the whole safe area: the bottom place, said so
    y, why = captions.choose_y(1080, 1920, [(0.05, 0.95)])
    assert y == pytest.approx(0.71) and "fills" in why
    # a face low in a wide frame: above it
    y, _ = captions.choose_y(1920, 1080, [(0.55, 0.95)])
    assert y + captions.HALF_BAND <= 0.55


def test_words_in_the_picture_push_the_captions_away():
    rows = [0.0] * 200
    for r in range(162, 182):            # hard edges (words) at 81-91 % of a wide frame's height
        rows[r] = 0.4
    y, _ = captions.choose_y(1920, 1080, [], rows)
    assert y + captions.HALF_BAND <= 0.811        # its band ends above the words in the picture
    plain, _ = captions.choose_y(1920, 1080, [], [0.0] * 200)
    assert plain == pytest.approx(0.86)


def test_face_spans_grow_down_for_the_chin_and_leave_out_faces_at_the_side():
    spans = captions.face_spans([[[100, 200, 100, 100, 0.9, "face"]], [[2, 10, 20, 20, 0.9, "face"]]], [(640, 1000), (640, 360)])
    assert spans == [(0.19, 0.35)]     # 200-10 to 300+50, of 1000; the second is outside the middle 80 %


@pytest.mark.skipif(not faces.ready(), reason="the vision environment is not installed here (scripts/install_vision.py)")
def test_the_face_finder_finds_a_face_in_a_black_and_white_photo_and_none_in_a_plain_picture(tmp_path):
    plain = tmp_path / "plain.png"
    Image.new("RGB", (320, 180), (90, 110, 130)).save(plain)
    found = asyncio.run(faces.find([FACE, plain]))
    assert found is not None and len(found[0]) >= 1 and found[1] == []
    x, y, w, h = found[0][0][:4]
    assert 60 < x + w / 2 < 280 and 80 < y + h / 2 < 330          # on the face, in the photo's 343x480


def test_without_the_face_finder_auto_keeps_to_the_safe_bottom(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    asyncio.run(library_media(clip))
    monkeypatch.setattr(faces, "ready", lambda: False)
    y, why = asyncio.run(captions.look_at(clip, 3.0, 320, 180, tmp_path))
    assert y == pytest.approx(0.86) and "isn't installed" in why


# ---------------------------------------------------------------- Marathi is refused

def test_marathi_and_urdu_letters_and_broken_letters_are_refused_in_plain_words():
    marathi = dict(HINDI, words=[{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.2} for i, w in enumerate(
        "रेबीज हा रोग कुत्रा चावले नंतर होतो आणि तो मानसात असतो या रोगा मध्ये रोगी पाणी पाहून घाबरतो".split())])
    assert "Marathi" in captions.language_problem(json.dumps(marathi, ensure_ascii=False))
    assert "Marathi" in captions.language_problem(json.dumps(dict(HINDI, language="mr"), ensure_ascii=False))
    assert "hi" in captions.language_problem(json.dumps(dict(HINDI, language="ur"), ensure_ascii=False))
    broken = dict(HINDI, words=[{"word": "रे" + chr(0xFFFD), "start": 0, "end": 1}])
    assert "broken" in captions.language_problem(json.dumps(broken, ensure_ascii=False))
    assert captions.language_problem(json.dumps(HINDI, ensure_ascii=False)) == ""     # Hindi is fine


# ---------------------------------------------------------------- the op

def _clip_and_transcript(client, me):
    clip = library_item(client, me, "Clip", "video", "speech.mp4",
                        ["-f", "lavfi", "-i", "color=c=0x334455:s=320x180:r=25:d=6", "-f", "lavfi", "-i", "sine=frequency=220:duration=6",
                         "-shortest", "-pix_fmt", "yuv420p"])
    folder = client.app.state.outputs.folder(me["id"])
    (folder / "transcript.json").write_text(json.dumps(HINDI, ensure_ascii=False), encoding="utf-8")
    transcript = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created) "
        "VALUES (?, 'upload/file', 'text', 'Transcript', 'transcript.json', '{}', '{}', 1)", (me["id"],))
    return clip, transcript


def test_captions_are_checked_before_anything_is_queued(client):
    me = register(client)
    clip, transcript = _clip_and_transcript(client, me)
    post = lambda **body: client.post("/api/edit/film", json=dict(op="captions", **body))
    assert post(video=clip, transcript=transcript, style="nonsense").status_code == 400
    assert post(video=clip, transcript=transcript, place="left").status_code == 400
    assert post(video=clip, transcript=transcript, fixes={"a": "<i>b</i>"}).status_code == 400
    assert post(video=transcript, transcript=transcript).status_code == 404     # a transcript is not a clip
    assert post(video=clip, transcript=clip).status_code == 404                 # a clip is not a transcript
    register(client, email="other@example.com")                                 # someone else may not use them
    assert post(video=clip, transcript=transcript).status_code == 404


def test_subtitles_style_captions_a_clip_with_srt_and_vtt_to_download(client):
    me = register(client)
    clip, transcript = _clip_and_transcript(client, me)
    response = client.post("/api/edit/film", json={"op": "captions", "video": clip, "transcript": transcript, "style": "subtitles",
                                                   "place": "auto", "fixes": {"साथ": "सात"}})
    assert response.status_code == 200, response.text
    job = after(client, response.json()["job"])
    assert job["status"] == "done", job["error"]
    made = [i for i in client.get("/api/library").json()["items"] if i["job_id"] == job["id"]]
    kinds = sorted((i["kind"], i["filename"].rsplit(".", 1)[1]) for i in made)
    assert kinds == [("text", "srt"), ("text", "vtt"), ("video", "mp4")]
    folder = client.app.state.outputs.folder(me["id"])
    srt = next((folder / i["filename"]).read_text(encoding="utf-8") for i in made if i["filename"].endswith(".srt"))
    assert "सात" in srt and "साथ" not in srt
    video = next(i for i in made if i["kind"] == "video")
    assert video["context"]["place"] in ("bottom", "middle", "top") and video["context"]["style"] == "subtitles"
    assert 0.1 <= video["context"]["place_y"] <= 0.9
    assert video["context"]["duration"] == pytest.approx(6, abs=0.2)


@needs_hyperframes
def test_a_caption_item_draws_on_a_clip_here(tmp_path):
    """The Done-when, small: a Hindi clip gets an item's captions with no manual timing (2 s, 320x180, one render)."""
    clip = tmp_path / "clip.mp4"
    asyncio.run(library_media(clip))
    made = asyncio.run(captions.make(clip, json.dumps(HINDI, ensure_ascii=False), tmp_path / "out.mp4", "highlight", "bottom",
                                     node="", work_dir=tmp_path / "w"))
    assert [p.suffix for p in made["files"]] == [".mp4", ".srt", ".vtt"]
    assert made["width"] == 320 and made["seconds"] == pytest.approx(3, abs=0.2)
    assert made["cues"] >= 1 and made["place"] == "bottom"


async def library_media(path):
    from scene import media
    await media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=320x180:r=30:d=3", "-f", "lavfi", "-i",
                        "sine=frequency=330:duration=3", "-shortest", "-pix_fmt", "yuv420p", path)


def test_a_marathi_transcript_is_refused_before_anything_is_queued(client):
    me = register(client)
    clip, transcript = _clip_and_transcript(client, me)
    folder = client.app.state.outputs.folder(me["id"])
    (folder / "transcript.json").write_text(json.dumps(dict(HINDI, language="mr"), ensure_ascii=False), encoding="utf-8")
    response = client.post("/api/edit/film", json={"op": "captions", "video": clip, "transcript": transcript, "style": "subtitles"})
    assert response.status_code == 400 and "Marathi" in response.json()["detail"]
    assert not [j for j in client.get("/api/jobs").json()["jobs"] if j.get("workflow") == "edit/captions"]
