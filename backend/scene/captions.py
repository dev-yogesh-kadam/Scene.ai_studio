"""Animated captions on a clip: the words and their times from a transcription (the studio's Transcribe workflow on
the ComfyUI server: Whisper large-v3 with forced alignment), shown in one of the caption items of the motion library or
as the house subtitles, and written as SRT and VTT to download.

Nothing here is timed by hand or by the model: the words, their times and the groups they are shown in come from the
transcript. Fixed words (a name, a brand) are put right with `fixes` without transcribing again: the corrected word
keeps the time of the word it replaces.

A caption item of the library is made for 1920x1080 with its words in its script. The studio makes its page from the
pinned file every time (library.variant_page): its words, groups and length replaced by the transcript's as JSON (words
with < or > are refused before), and its frame set to the clip's shape. On a portrait or square clip the item is laid
out on a frame 1200 wide and scaled down by 0.9, so the words stay as large as a phone wants them. The whole caption
layer is then moved to its place (`place`): inside the safe area of the clip's shape, and with "auto" off the face and
off words already in the picture (OpenCV's face finders in the vision environment, faces.py; see `look_at`).
"""

import json
import re
import unicodedata
from pathlib import Path

from .media import MediaError

# style -> (library item, the script's variable that holds its words, how it groups them, most words a group)
# groups: "own" the item groups the words itself; "raw" RAW_GROUPS [[first, last]]; "objects" GROUPS [{wordStart,
# wordEnd, start, end}]; "lines" BLOCKS of two lines; "single" one word at a time.
STYLES = {
    "pill-karaoke": ("caption-pill-karaoke", "TRANSCRIPT", "own", 4),
    "highlight": ("caption-highlight", "WORDS", "raw", 4),
    "weight-shift": ("caption-weight-shift", "TRANSCRIPT", "own", 4),
    "neon-accent": ("caption-neon-accent", "TRANSCRIPT", "own", 4),
    "emoji-pop": ("caption-emoji-pop", "TRANSCRIPT", "own", 3),
    "glitch-rgb": ("caption-glitch-rgb", "TRANSCRIPT", "own", 4),
    "clip-wipe": ("caption-clip-wipe", "WORDS", "raw", 4),
    "particle-burst": ("caption-particle-burst", "WORDS", "raw", 4),
    "gradient-fill": ("caption-gradient-fill", "WORDS", "objects", 4),
    "matrix-decode": ("caption-matrix-decode", "WORDS", "objects", 4),
    "neon-glow": ("caption-neon-glow", "WORDS", "objects", 4),
    "kinetic-slam": ("caption-kinetic-slam", "WORDS", "single", 1),
    "texture": ("caption-texture", "WORDS", "single", 1),
    "editorial-emphasis": ("caption-editorial-emphasis", "W", "lines", 5),
}
# Not caption styles here: caption-parallax-layers fills the frame (its words reach the top edge, never inside the safe
# area), caption-camera-follow is not timed to speech (a word every 0.52 s), caption-blend-difference failed its test.
SUBTITLES = "subtitles"          # the house subtitles (film.burn_subtitles), plain and quick
PLACES = ("auto", "bottom", "middle", "top")
WORDS_MOST = 4000                # words in one clip's captions
FIXES_MOST = 40
GROUP_CHARS = 26                 # letters of one group (a Devanagari syllable counts as one)
PAUSE = 0.35                     # a pause this long starts a new group
HOLD = 0.5                       # a group stays this long after its last word, unless the next comes sooner
SECONDS_MOST = 180
# Where each item's words sit in its own 1920x1080 frame (the middle of the words, px from the top) and what it sets them
# from: "bottom" keeps its distance from the bottom on a taller frame, "middle" from the middle, "top" from the top.
# Measured with scripts/calibrate_captions.py on 26 Dec 2026 (1920x1080, 1080x1920 and 1080x1080 all fit these).
ITEM_Y = {"caption-pill-karaoke": (870, "bottom"), "caption-highlight": (889, "bottom"), "caption-weight-shift": (836, "bottom"),
          "caption-neon-accent": (846, "bottom"), "caption-emoji-pop": (854, "bottom"), "caption-glitch-rgb": (906, "bottom"),
          "caption-clip-wipe": (914, "bottom"), "caption-particle-burst": (907, "bottom"), "caption-gradient-fill": (892, "bottom"),
          "caption-matrix-decode": (908, "bottom"), "caption-neon-glow": (912, "bottom"), "caption-kinetic-slam": (530, "middle"),
          "caption-texture": (562, "middle"), "caption-editorial-emphasis": (710, "top")}
ENDS = re.compile(r"[.,!?;:।॥…]$")


class CaptionError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- words

def _plain(text):
    return " ".join(unicodedata.normalize("NFC", str(text or "")).split())


def words_of(transcript):
    """The words of a transcription with their times: [{"text", "start", "end"}] in order. Reads the Transcribe
    workflow's JSON (its top-level "words", or each segment's "words", as WhisperX writes) or a list of words. A word
    the aligner could not time (a number, a sign) gets the time between its neighbours. Raises CaptionError."""
    try:
        data = json.loads(transcript) if isinstance(transcript, (str, bytes)) else transcript
    except ValueError:
        raise CaptionError("The transcript is not a transcription's JSON.")
    raw = []
    if isinstance(data, dict) and isinstance(data.get("words"), list):
        raw = data["words"]
    elif isinstance(data, dict) and isinstance(data.get("segments"), list):
        for seg in data["segments"]:
            raw += (seg.get("words") or []) if isinstance(seg, dict) else []
    elif isinstance(data, list):
        raw = data
    words = []
    for w in raw:
        if not isinstance(w, dict):
            continue
        text = _plain(w.get("word") if w.get("word") is not None else w.get("text"))
        if not text:
            continue
        num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v >= 0 else None
        words.append({"text": text[:60], "start": num(w.get("start")), "end": num(w.get("end"))})
    if not words or not any(w["start"] is not None for w in words):
        raise CaptionError("The transcript has no times for its words. Transcribe the clip with the Transcribe workflow "
                           "(Language hi for Hindi) and give that transcription.")
    if len(words) > WORDS_MOST:
        raise CaptionError("The transcript has {} words; captions take at most {}.".format(len(words), WORDS_MOST))
    for i, w in enumerate(words):   # untimed words: between the neighbours that have times
        if w["start"] is None or w["end"] is None:
            before = next((words[j]["end"] or words[j]["start"] for j in range(i - 1, -1, -1) if words[j]["start"] is not None), 0.0)
            after = next((words[j]["start"] for j in range(i + 1, len(words)) if words[j]["start"] is not None), before + 0.4)
            w["start"] = w["start"] if w["start"] is not None else before
            w["end"] = w["end"] if w["end"] is not None and w["end"] >= w["start"] else max(w["start"] + 0.05, min(after, w["start"] + 0.4))
    out, last = [], 0.0
    for w in words:   # in time order, never going back
        start = max(round(w["start"], 3), last)
        end = max(round(w["end"], 3), start + 0.04)
        out.append({"text": w["text"], "start": start, "end": round(end, 3)})
        last = start
    return out


# Marathi can't be captioned yet: the Transcribe workflow has no Marathi (its "auto" finds Marathi but breaks its letters,
# and "hi" turns Marathi into Hindi words). Words common in Marathi and not in Hindi, to tell a Marathi clip transcribed
# as Hindi; a share of them over MARATHI_SHARE (and at least MARATHI_LEAST) refuses the captions.
MARATHI_WORDS = {"आहे", "अहे", "आहेत", "आणि", "आनि", "मध्ये", "मधे", "मदे", "नाही", "झाले", "झाला", "झाली", "जाले",
                 "जालेला", "जालेली", "असतो", "असते", "असतात", "करून", "करुन", "त्याला", "तयाला", "तेला", "लागतात", "आहोत",
                 "असे", "अशी", "असा", "होतो", "त्यामुळे", "मुले", "पासून", "पासुन", "हा", "केली", "केले", "सगळे", "सगले",
                 "त्याचे", "त्याची", "त्याचा", "त्याच्या", "पण", "आपल्या", "मुलगी", "मुलगा"}
# ...and Marathi's case endings on a word of four letters or more (शेतकर्याचे, त्याला, करून), rare in Hindi.
MARATHI_ENDING = re.compile("(चे|ची|चा|च्या|ाला|ून|ुन|ाने|ांना|ानं)$")
# Measured on 26 Dec 2026: Hindi and Hinglish transcripts 0-1 % of their words, Marathi transcribed as Hindi 17-19 %.
MARATHI_SHARE, MARATHI_LEAST = 0.06, 5
BROKEN = chr(0xFFFD)   # the replacement character: letters the transcription could not write
NOT_YET = ("Captions in Marathi aren't offered yet: the transcription can't write Marathi correctly (it breaks its "
           "letters, or turns it into Hindi words), and wrong words would be put on the video.")


def language_problem(transcript):
    """Why a transcription can't be captioned, in plain words, or "": Marathi (said by the transcription, or found in
    its words), Urdu letters (Hindi transcribed with "auto": transcribe it again with Language hi), broken letters."""
    try:
        data = json.loads(transcript) if isinstance(transcript, (str, bytes)) else transcript
    except ValueError:
        return ""
    said = str((data or {}).get("language") or "").lower() if isinstance(data, dict) else ""
    if said == "mr":
        return NOT_YET
    urdu = ("This transcription is in Urdu letters: Hindi transcribed with Language \"auto\" comes out so. Transcribe "
            "the clip again with Language \"hi\".")
    if said == "ur":
        return urdu
    try:
        texts = [w["text"] for w in words_of(data)]
    except CaptionError:
        return ""
    letters = [c for t in texts for c in t if unicodedata.category(c).startswith("L")]
    if letters and sum(1 for c in letters if "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f") / len(letters) > 0.3:
        return urdu   # by the letters themselves, whatever the transcription says its language is
    if any(BROKEN in t for t in texts):
        return "The transcription has broken letters in it, so its words can't be put on the video. " + NOT_YET
    letters = [re.sub(r"[^\u0900-\u097F]", "", t) for t in texts]
    hits = sum(1 for t in letters if t in MARATHI_WORDS or (len(t) >= 4 and MARATHI_ENDING.search(t)))
    if hits >= MARATHI_LEAST and hits / max(1, len(texts)) >= MARATHI_SHARE:
        return NOT_YET
    return ""


PLAIN = re.compile(r"[<>]|&#?\w+;|javascript:|[\x00-\x08\x0b\x0c\x0e-\x1f]", re.IGNORECASE)


def check_fixes(fixes):
    """Fixed words: {"what was heard": "what is right"}, at most 40, plain words. Returns [(heard words, right)]."""
    if fixes in (None, ""):
        return []
    if not isinstance(fixes, dict):
        raise CaptionError("fixes is an object of \"what was heard\": \"what is right\".")
    if len(fixes) > FIXES_MOST:
        raise CaptionError("At most {} fixes.".format(FIXES_MOST))
    out = []
    for heard, right in fixes.items():
        if not isinstance(right, str) or not isinstance(heard, str):
            raise CaptionError("Each fix is words: \"heard\": \"right\".")
        heard, right = _plain(heard), _plain(right)
        if not heard or not right or len(heard) > 80 or len(right) > 80 or PLAIN.search(heard + right):
            raise CaptionError("A fix is plain words of at most 80 characters: no HTML, no < or >.")
        out.append((heard.split(), right))
    return out


def _key(word):
    """A word as fixes match it: without case, punctuation and symbols (Unicode P* and S*), every letter and every
    vowel sign kept (टाटा and टूटा stay two words)."""
    return "".join(c for c in unicodedata.normalize("NFC", word).lower() if unicodedata.category(c)[0] not in "PSZC")


def apply_fixes(words, fixes):
    """The words with each fix put in: a run of heard words (matched without case and punctuation) becomes the right
    words, which share that run's time. Returns (words, how many runs were fixed)."""
    fixes = sorted(fixes, key=lambda f: -len(f[0]))
    out, i, done = [], 0, 0
    while i < len(words):
        for heard, right in fixes:
            n = len(heard)
            if [_key(w["text"]) for w in words[i:i + n]] == [_key(h) for h in heard]:
                start, end = words[i]["start"], words[i + n - 1]["end"]
                tail = re.search(r"[.,!?;:।॥…]+$", words[i + n - 1]["text"])
                parts = right.split()
                if tail and not ENDS.search(parts[-1]):
                    parts[-1] += tail.group(0)
                step = (end - start) / len(parts)
                out += [{"text": p, "start": round(start + k * step, 3), "end": round(start + (k + 1) * step, 3)} for k, p in enumerate(parts)]
                i += n
                done += 1
                break
        else:
            out.append(words[i])
            i += 1
    return out, done


def _letters(text):
    """Letters as a reader counts them: a Devanagari syllable (with its vowel signs and virama joins) is one."""
    return sum(1 for c in text if not unicodedata.category(c).startswith("M") and c not in (chr(0x200C), chr(0x200D)))


def groups(words, most=4, chars=GROUP_CHARS):
    """The words in groups shown one at a time: [{"first", "last", "start", "end"}]. A group ends at a pause, after a
    word that ends a phrase (. , ? ! ।), at `most` words or `chars` letters. It stays on screen HOLD seconds after its
    last word, or until the next group starts."""
    out, current, length = [], [], 0
    for i, w in enumerate(words):
        size = _letters(w["text"])
        if current and (len(current) >= most or length + 1 + size > chars or w["start"] - words[current[-1]]["end"] >= PAUSE):
            out.append(current)
            current, length = [], 0
        current.append(i)
        length += size + (1 if length else 0)
        if ENDS.search(w["text"]):
            out.append(current)
            current, length = [], 0
    if current:
        out.append(current)
    found = []
    for n, g in enumerate(out):
        nxt = words[out[n + 1][0]]["start"] if n + 1 < len(out) else None
        end = words[g[-1]]["end"] + HOLD
        if nxt is not None:
            end = min(end, nxt - 0.04)
        found.append({"first": g[0], "last": g[-1], "start": words[g[0]]["start"], "end": round(max(end, words[g[-1]]["end"]), 3)})
    return found


# ---------------------------------------------------------------------------------------------- SRT and VTT

def _stamp(seconds, comma):
    ms = max(0, int(round(seconds * 1000)))
    return "{:02d}:{:02d}:{:02d}{}{:03d}".format(ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, "," if comma else ".", ms % 1000)


def cues(words, found):
    return [(g["start"], g["end"], " ".join(w["text"] for w in words[g["first"]:g["last"] + 1])) for g in found]


def srt(cue_list):
    return "".join("{}\n{} --> {}\n{}\n\n".format(n, _stamp(a, True), _stamp(b, True), text) for n, (a, b, text) in enumerate(cue_list, 1))


def vtt(cue_list):
    return "WEBVTT\n\n" + "".join("{}\n{} --> {}\n{}\n\n".format(n, _stamp(a, False), _stamp(b, False), text.replace("-->", "->"))
                                   for n, (a, b, text) in enumerate(cue_list, 1))


# ---------------------------------------------------------------------------------------------- the item's page

def frame_for(width, height):
    """(virtual width, virtual height, scale): the frame a caption item is laid out on, and how it is scaled to the
    clip. A wide clip keeps the item's 1920 px width; a portrait or square one is laid out 1200 wide, scaled by 0.9 of
    the clip's width over 1080, so the words keep a phone's size."""
    if width / height >= 1.2:
        vw = 1920
    else:
        vw = 1200
    scale = width / vw
    return vw, int(round(height / scale)), scale


def _array_span(text, name):
    """(start, end) of `var NAME = [ ... ];` in a script (the brackets matched), or None."""
    found = re.search(r"\b(?:var|let|const)\s+" + re.escape(name) + r"\s*=\s*\[", text)
    if not found:
        return None
    depth, at = 0, found.end() - 1
    for k in range(at, len(text)):
        if text[k] == "[":
            depth += 1
        elif text[k] == "]":
            depth -= 1
            if depth == 0:
                end = k + 1
                if text[end:end + 1] == ";":
                    end += 1
                return found.start(), end
    return None


def _js(value):
    """JSON safe inside a <script>: never a closing tag, never a line break JavaScript reads as the end of a line."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e") \
        .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _replace(text, name, value):
    span = _array_span(text, name)
    if span is None:
        raise CaptionError("the caption style's page has no {} to put the words in".format(name))
    return text[:span[0]] + "var {} = {};".format(name, value) + text[span[1]:]


def _keywords(words, found):
    """One word a group to make stand out (the longest of a group of two or more): their places."""
    out = []
    for g in found:
        if g["last"] > g["first"]:
            out.append(max(range(g["first"], g["last"] + 1), key=lambda i: (_letters(words[i]["text"]), -i)))
    return out


def item_page(style, text, words, seconds, width, height):
    """A caption item's page (`text`, its pinned file) with the transcript's words, groups and length, laid out on the
    clip's frame (frame_for). Raises CaptionError."""
    if style not in STYLES:
        raise CaptionError("There is no caption style \"{}\".".format(style))
    _, var, kind, most = STYLES[style]
    for w in words:
        if PLAIN.search(w["text"]):
            raise CaptionError("A word of the transcript has HTML in it.")
    found = groups(words, most)
    plain = [{"text": w["text"], "start": w["start"], "end": w["end"]} for w in words]
    text = _replace(text, var, _js(plain))
    if kind == "raw":
        text = _replace(text, "RAW_GROUPS", _js([[g["first"], g["last"]] for g in found]))
    elif kind == "objects":
        text = _replace(text, "GROUPS", _js([{"wordStart": g["first"], "wordEnd": g["last"], "start": g["start"], "end": g["end"]}
                                             for g in found]))
    elif kind == "lines":
        blocks = []
        for g in found:
            span = list(range(g["first"], g["last"] + 1))
            big = max(span, key=lambda i: _letters(words[i]["text"])) if len(span) >= 3 else None
            cut = (len(span) + 1) // 2 if len(span) > 2 else len(span)
            line = lambda part: [[i, "e" if i == big else "n"] for i in part]
            blocks.append({"line1": line(span[:cut]), **({"line2": line(span[cut:])} if span[cut:] else {})})
        text = _replace(text, "BLOCKS", _js(blocks))
    keys = _keywords(words, found)
    text = re.sub(r"(\b(?:var|let|const)\s+KEYWORDS\s*=\s*new Set\(\s*)\[[\d,\s]*\](\s*\))",
                  lambda m: m.group(1) + _js(keys) + m.group(2), text)
    # its length
    text = re.sub(r"(\b(?:var|let|const)\s+(?:DURATION|DUR)\s*=\s*)[\d.]+", lambda m: m.group(1) + "{:g}".format(seconds), text)
    text = re.sub(r"(<[^>]*\bdata-composition-id\s*=[^>]*\bdata-duration\s*=\s*[\"'])[\d.]+([\"'])",
                  lambda m: m.group(1) + "{:g}".format(seconds) + m.group(2), text, count=1, flags=re.S)
    # its frame: 1920x1080 -> the clip's shape (the widths it fits words in scaled with it)
    vw, vh, _ = frame_for(width, height)
    if (vw, vh) != (1920, 1080):
        text = re.sub(r"(?<![\d.])1920(?![\d.])", str(vw), text)
        text = re.sub(r"(?<![\d.])1080(?![\d.])", str(vh), text)
        text = re.sub(r"(?<![\d.#])(1[4-8]\d\d)(?=px\b|;|,|\))", lambda m: str(int(round(int(m.group(1)) * vw / 1920))), text)
    return text


def item_y(item_name, vh):
    """Where an item's words sit in its frame of height vh (px from the top)."""
    y, anchor = ITEM_Y.get(item_name, (540, "middle"))
    return {"bottom": vh - (1080 - y), "middle": vh / 2 + (y - 540)}.get(anchor, y)


# ---------------------------------------------------------------------------------------------- the safe area and the place

def safe_area(width, height):
    """Where the middle of the words goes for each named place, in px of the clip, the room it may move in ("range",
    for "auto") and its shift sideways: a wide frame keeps to the title-safe 90 %; a portrait one keeps clear of the
    phone apps' own buttons and words (the bottom fifth, the top tenth, the right eighth); a square one between."""
    ratio = width / height
    if ratio >= 1.2:
        named, span, shift = (0.86, 0.5, 0.14), (0.10, 0.88), 0.0
    elif ratio <= 0.8:
        named, span, shift = (0.71, 0.55, 0.2), (0.14, 0.80), -0.03
    else:
        named, span, shift = (0.83, 0.5, 0.16), (0.12, 0.86), -0.015
    return {"bottom": named[0] * height, "middle": named[1] * height, "top": named[2] * height,
            "range": (span[0] * height, span[1] * height), "shift": shift * width}


HALF_BAND = 0.05     # half the height the words take, of the frame's height
FACE_GROW = (0.15, 0.1, 0.5)   # a face's box grows this much of its size sideways, up, and down (chin, beard, neck)


def face_spans(found, sizes):
    """The heights (top, bottom), as shares of the frame, that the faces found cover (each box grown by FACE_GROW),
    over every frame: found is faces.find's list, sizes each frame's (width, height). A face wholly outside the middle
    80 % of the width (where the words are) is left out."""
    spans = []
    for boxes, (w, h) in zip(found, sizes):
        for x, y, bw, bh, *_ in boxes or []:
            left, right = (x - FACE_GROW[0] * bw) / w, (x + bw + FACE_GROW[0] * bw) / w
            if right < 0.1 or left > 0.9:
                continue
            spans.append((max(0.0, (y - FACE_GROW[1] * bh) / h), min(1.0, (y + bh + FACE_GROW[2] * bh) / h)))
    return spans


def edge_rows(pictures):
    """For each of 200 rows from top to bottom, the share of hard edges (words already in the picture, a logo) across
    the middle 80 % of the width, on average over the frames (PIL images)."""
    from PIL import ImageFilter

    rows = [0.0] * 200
    for picture in pictures:
        small = picture.convert("L").resize((160, 200)).filter(ImageFilter.FIND_EDGES).load()
        for y in range(200):
            rows[y] += sum(1 for x in range(16, 144) if small[x, y] > 90) / 128 / len(pictures)
    return rows


def choose_y(width, height, spans, rows=None):
    """The middle of the words for "auto", as a share of the height, and why: the place nearest the bottom place of the
    safe area whose band touches no face, and that has few hard edges (words in the picture). When every place in the
    safe area touches a face, the bottom place, said so."""
    area = safe_area(width, height)
    low, high = area["range"][0] / height, area["range"][1] / height
    bottom = area["bottom"] / height
    steps = [round(low + i * 0.01, 2) for i in range(int(round((high - low) / 0.01)) + 1)]
    free = [y for y in steps if all(y + HALF_BAND <= top or y - HALF_BAND >= end for top, end in spans)]
    if not free:
        return bottom, "a face fills the safe area of the frame: kept to the bottom of it"

    def busy(y):
        if not rows:
            return 0.0
        a, b = int(max(0, (y - HALF_BAND) * len(rows))), int(min(len(rows), (y + HALF_BAND) * len(rows)))
        return sum(rows[a:b]) / max(1, b - a)

    best = min(free, key=lambda y: (abs(y - bottom) + 2 * busy(y), -y))
    why = "at {:.0f} % of the height".format(best * 100)
    if spans:
        why += ", off the face{} found".format("s" if len(spans) > 1 else "")
    if busy(best) > 0.15:
        why += " (the picture has hard edges there: look at it)"
    return best, why


def place_label(y):
    return "bottom" if y >= 0.6 else "top" if y <= 0.4 else "middle"


# ---------------------------------------------------------------------------------------------- the project

def project_files(style, item, words, seconds, width, height, place, clip_name=None):
    """The files of a motion project of a caption item: {"index.html", "library.json"}. Without a clip (the captions
    op), the captions alone on a see-through ground, laid on the clip by ffmpeg after; with clip_name (a check by hand,
    scripts/sample_captions.py --stills), over the clip, muted. place: bottom, middle or top, or where the middle of the
    words goes as a share of the height (choose_y)."""
    vw, vh, scale = frame_for(width, height)
    area = safe_area(width, height)
    centre = area[place] if isinstance(place, str) else float(place) * height
    dy = centre - item_y(item["name"], vh) * scale
    variant = {"captions": {"style": style, "words": words, "seconds": seconds, "size": [width, height]}}
    from . import library   # library builds the page from the pinned file (library.variant_page)
    target, _ = library.variant_page(item, variant)
    root_id = library._root_id(item["primary"]["source"].read_text(encoding="utf-8", errors="replace")) or item["name"]
    mount = ('<div id="captions" class="clip" data-composition-id="{}" data-composition-src="{}" data-start="0" '
             'data-duration="{:g}" data-track-index="1" data-width="{}" data-height="{}"></div>').format(root_id, target, seconds, vw, vh)
    index = """<!doctype html>
<html lang="hi">
<head>
<meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
html, body {{ margin: 0; width: {w}px; height: {h}px; overflow: hidden; background: {ground}; }}
#root {{ position: relative; width: {w}px; height: {h}px; overflow: hidden; }}
#clip {{ position: absolute; left: 0; top: 0; width: {w}px; height: {h}px; object-fit: cover; }}
#caption-layer {{ position: absolute; left: 0; top: 0; width: {vw}px; height: {vh}px; transform-origin: 0 0;
  transform: translate({dx:.1f}px, {dy:.1f}px) scale({s:.5f}); }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{d:g}">
{video}<div id="caption-layer" data-track-kind="captions">{mount}</div>
</div>
<script>
window.__timelines = window.__timelines || {{}};
window.__timelines["main"] = gsap.timeline({{ paused: true }});
</script>
</body>
</html>
""".format(w=width, h=height, vw=vw, vh=vh, s=scale, dx=area["shift"], dy=dy, d=seconds, mount=mount,
           ground="#000" if clip_name else "transparent",
           video='<video id="clip" class="clip" src="assets/{}" data-start="0" data-duration="{:g}" data-track-index="0" muted '
                 'playsinline></video>\n'.format(clip_name, seconds) if clip_name else "")
    library_json = {"items": {item["name"]: {"title": item["title"], "variants": [variant]}}}
    return {"index.html": index, "library.json": json.dumps(library_json, ensure_ascii=False, indent=1)}


# ---------------------------------------------------------------------------------------------- the job

FRAMES_LOOKED_AT = 6


async def look_at(video, seconds, width, height, work):
    """Where the words go on this clip ("auto"): (share of the height, why). Six frames are looked at: the faces in
    them (faces.find: OpenCV's face finders in the vision environment) and their hard edges (words in the picture).
    Without the face finder, or with no frame to look at, the safe bottom place, said so."""
    from PIL import Image
    from . import faces, media

    paths, pictures, sizes = [], [], []
    for n in range(FRAMES_LOOKED_AT):
        at = seconds * (n + 0.5) / FRAMES_LOOKED_AT
        path = Path(work) / "look_{}.jpg".format(n)
        try:
            await media.frame_at(video, at, path, width=640)
            with Image.open(path) as picture:
                pictures.append(picture.copy())
                sizes.append(picture.size)
            paths.append(path)
        except (MediaError, OSError):
            continue
    bottom = safe_area(width, height)["bottom"] / height
    if not pictures:
        return bottom, "no frame could be read: the bottom of the safe area"
    found = await faces.find(paths)
    if found is None:
        return bottom, "the face finder isn't installed here: the bottom of the safe area"
    return choose_y(width, height, face_spans(found, sizes), edge_rows(pictures))


MP4_AUDIO = {"aac", "mp3", "alac", "ac3", "eac3", "opus", "flac"}   # sounds an MP4 holds as they are (else: AAC)
LAYER_SIDE = 1920    # the captions layer's long side at most (scaled up to the clip by ffmpeg)
LAYER_FPS = 30       # and its frames a second at most


def layer_size(width, height, rate):
    """(width, height, fps) the captions are drawn at for a clip of width x height at `rate` frames a second: its
    shape, the long side at most LAYER_SIDE (even sides), and the frame rate of HyperFrames' (24, 25, 30) nearest the
    clip's, at most LAYER_FPS."""
    k = min(1.0, LAYER_SIDE / max(width, height))
    lw, lh = max(16, int(round(width * k / 2)) * 2), max(16, int(round(height * k / 2)) * 2)
    fps = min((24, 25, 30), key=lambda f: (abs(f - min(float(rate or 30), LAYER_FPS)), f))
    return lw, lh, fps


async def make(video, transcript_text, target, style, place="auto", fixes=None, node="", work_dir=None):
    """The clip with its captions, and its captions as SRT and VTT beside it. style: one of STYLES or "subtitles".
    Returns what edits.run files: {"seconds", "width", "height", "files", "each", ...what was done}."""
    import tempfile
    from . import film, media, motion

    problem = language_problem(transcript_text)
    if problem:
        raise CaptionError(problem)
    words, fixed = apply_fixes(words_of(transcript_text), check_fixes(fixes))
    found = await media.probe(video)
    # the size it plays at (a phone's clip stored on its side is turned by ffmpeg as it decodes), made even for H.264
    width, height, seconds = found["display_width"] // 2 * 2, found["display_height"] // 2 * 2, found["seconds"]
    if not width or not height or seconds <= 0:
        raise CaptionError("The clip has no picture to put captions on.")
    if seconds > SECONDS_MOST:
        raise CaptionError("Captions go on a clip of at most {} s; this one is {:.0f} s. Cut it into parts.".format(SECONDS_MOST, seconds))
    words = [w for w in words if w["start"] < seconds]
    if not words:
        raise CaptionError("None of the transcript's words fall inside the clip: is it this clip's transcription?")
    for w in words:
        w["end"] = min(w["end"], seconds)
    shown = cues(words, groups(words, STYLES[style][3] if style in STYLES else 4))
    target = Path(target)
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    srt_file, vtt_file = target.with_name(target.stem + "_captions.srt"), target.with_name(target.stem + "_captions.vtt")
    with tempfile.TemporaryDirectory(dir=work_dir, ignore_cleanup_errors=True) as work:
        why = ""
        if place == "auto":
            place, why = await look_at(video, seconds, width, height, work)
        y = place if not isinstance(place, str) else safe_area(width, height)[place] / height
        if style == SUBTITLES:
            k, side = height / 1080, place_label(y) if place_label(y) != "middle" else "bottom"
            margin = (1 - y - 0.025) * height if side == "bottom" else (y - 0.025) * height
            look = film.subtitle_style({"place": side, "karaoke": "word", "margin": int(min(600, max(0, margin / k)))})
            timed = [(a, b, text, [(w["text"], w["start"], w["end"]) for w in words if a <= w["start"] < b]) for a, b, text in shown]
            made = await film.burn_subtitles(video, timed, target, look)
        else:
            from . import library
            item = library.catalogue().get(STYLES[style][0])
            if item is None or not item["primary"]:
                raise CaptionError("The caption style \"{}\" is not in the library here.".format(style))
            # Only the captions are drawn by HyperFrames, on a see-through ground, at most 1920 px on the long side and
            # 30 frames a second (words need no more): a 180 s clip of any size and frame rate fits one render, and the
            # clip's own pictures are never decoded by Chrome. ffmpeg lays them on the clip at its own size and rate.
            lw, lh, lfps = layer_size(width, height, await media.frame_rate(video))
            project = Path(work) / "captions"
            project.mkdir()
            for name, text in project_files(style, item, words, round(seconds, 3), lw, lh, place).items():
                (project / name).write_text(text, encoding="utf-8", newline="\n")
            layer = Path(work) / "captions.webm"
            await motion.render_project(project, layer, fps=lfps, fmt="webm", review=False, node=node, work_dir=work)
            # the clip at its played size (anamorphic pixels made square, so its shape is kept) made even (H.264 in
            # yuv420p takes no odd side), the captions scaled to it; its sound copied when an MP4 can hold every one of
            # its tracks, else made AAC
            sound = ["-c:a", "copy"] if all(c in MP4_AUDIO for c in found["audio_codecs"]) else ["-c:a", "aac", "-b:a", "192k"]
            await media._ffmpeg("-loglevel", "error", "-i", video, "-c:v", "libvpx-vp9", "-i", layer, "-filter_complex",
                                "[0:v]scale={w}:{h}:flags=bicubic,setsar=1[b];[1:v]scale={w}:{h}:flags=lanczos,format=yuva420p[c];"
                                "[b][c]overlay=0:0:eof_action=pass:format=auto,format=yuv420p[v]".format(w=width, h=height),
                                "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                                *sound, "-movflags", "+faststart", target, limit=3600)
            made = await media.probe(target)
    srt_file.write_text(srt(shown), encoding="utf-8")
    vtt_file.write_text(vtt(shown), encoding="utf-8")
    return {"seconds": made["seconds"], "width": made["width"], "height": made["height"],
            "files": [target, srt_file, vtt_file],
            "each": [{}, {"_kind": "text", "_name": "Captions (SRT)"}, {"_kind": "text", "_name": "Captions (VTT)"}],
            "style": style, "place": place_label(y), "place_y": round(y, 3), **({"why": why} if why else {}), "words": len(words), "cues": len(shown),
            **({"fixed": fixed} if fixes else {})}
