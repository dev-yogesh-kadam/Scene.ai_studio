"""Sound in motion pages (Task 21 Part 3): HyperFrames 0.9.22 mixes in the page's own attributes (data-volume, fades,
data-automation lanes, data-fx-chain effects; see its media-use/references/mixing.md). The studio only checks them and
fills in what needs measuring:

- check(): every data-fx-chain and data-automation of a page, read as HyperFrames reads them, before the render. A
  broken chain makes the whole mix fail, so each problem is said in plain words with the element it is on.
- ducks: `data-duck-under="<voice id>"` on a music bed asks the studio to write its volume lane: the bed dips to
  `data-duck-level` (0.35) wherever the voice's own file has sound (measured, not guessed), and comes back up after.
- the film tool's level and cut_pauses ops (edits.py) and motion_use's beats_from (library items with a beat grid).
"""

import html
import json
import re

# HyperFrames 0.9.22's effects and their parameters (HF_AUDIO_FX in its core): {type: {param: (min, max, automatable)
# or ("enum", options)}}. tests/test_sound.py checks this against the installed package.
EFFECTS = {
    "gain": {"gain": (-60, 12, True)},
    "peaking": {"frequency": (20, 20000, True), "gain": (-40, 40, True), "q": (0.1, 20, True)},
    "lowshelf": {"frequency": (20, 2000, True), "gain": (-40, 40, True)},
    "highshelf": {"frequency": (500, 20000, True), "gain": (-40, 40, True)},
    "highpass": {"frequency": (20, 20000, True), "q": (0.1, 20, True), "poles": ("enum", ("1", "2"))},
    "lowpass": {"frequency": (100, 20000, True), "q": (0.1, 20, True), "poles": ("enum", ("1", "2"))},
    "compressor": {"threshold": (-60, 0, False), "ratio": (1, 20, False), "attack": (0.01, 2000, False),
                   "release": (0.01, 9000, False), "knee": (1, 8, False), "makeup": (0, 36, False), "mix": (0, 1, False)},
    "limiter": {"limit": (-24, 0, False), "attack": (0.1, 80, False), "release": (1, 8000, False), "level_out": (-24, 24, False)},
    "truepeak": {"ceiling": (-24, 0, False), "lookahead": (0.5, 10, False), "release": (10, 2000, False)},
    "gate": {"threshold": (-80, 0, False), "range": (-80, 0, False), "ratio": (1, 20, False), "attack": (0.01, 9000, False),
             "release": (0.01, 9000, False), "knee": (1, 8, False)},
    "saturate": {"type": ("enum", ("tanh", "atan", "cubic", "exp", "alg", "quintic", "sin", "erf", "hard")),
                 "threshold": (-40, 0, False), "output": (-24, 24, True), "oversample": (1, 8, False)},
    "bitcrush": {"bits": (1, 32, False), "samples": (1, 250, False), "mix": (0, 1, False)},
    "pitchshift": {"semitones": (-12, 12, False), "mix": (0, 1, False)},
    "delay": {"time": (1, 5000, True), "feedback": (0.01, 0.95, True), "mix": (0, 1, True)},
    "chorus": {"delay": (1, 100, True), "depth": (0, 10, True), "speed": (0.01, 10, True), "mix": (0, 1, True)},
    "phaser": {"in_gain": (0, 1, True), "out_gain": (0, 2, True), "delay": (0.1, 5, False), "decay": (0, 0.99, False),
               "speed": (0.1, 2, True), "type": ("enum", ("0", "1"))},
    "reverb": {"size": (0.05, 1, False), "damping": (0, 1, False), "wet": (0, 1, True), "dry": (0, 1, True)},
}
NODE_KEYS = {"type", "id", "label", "enabled", "params", "fromCarve", "fromPreset", "fromEq", "fromLeveller", "presetAmount"}
POINTS_MOST = 512
RATE = (0.1, 10)
VOLUME = (0, 3.98)
IDS = re.compile(r"""(?<![\w-])id\s*=\s*["']([^"']+)["']""")
TAG = re.compile(r"<(audio|video|hf-audio-group)\b[^>]*>", re.IGNORECASE | re.DOTALL)
TAG_START = re.compile(r"<(audio|video|hf-audio-group)\b", re.IGNORECASE)
ATTR = r"""(?<![\w-]){}\s*=\s*(?:"([^"]*)"|'([^']*)')"""


def tags(text, start):
    """(the match of `start`, the whole tag up to its ">") for each tag `start` finds, as re.finditer would find
    `start` + "[^>]*>", in linear time: a page of "<video x <video x ..." with no ">" is read once, not once a tag."""
    at = 0
    while True:
        found = start.search(text, at)
        if not found:
            return
        end = text.find(">", found.end())
        if end < 0:   # no ">" after it: no later tag closes either
            return
        yield found, text[found.start():end + 1]
        at = end + 1


def attr(tag, name):
    """An attribute's value as HyperFrames reads it (entities decoded), or None."""
    found = re.search(ATTR.format(re.escape(name)), tag, re.IGNORECASE)
    if not found:
        return None
    return html.unescape(found.group(1) if found.group(1) is not None else found.group(2))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf")


def chain_problems(text):
    """What is wrong with one data-fx-chain value ([] when nothing), and its node ids."""
    try:
        chain = json.loads(text)
    except ValueError as error:
        return ["its data-fx-chain is not valid JSON ({})".format(str(error)[:80])], {}
    if not isinstance(chain, dict) or chain.get("version") != 1 or not isinstance(chain.get("nodes"), list):
        return ['its data-fx-chain must be {"version": 1, "nodes": [...]}'], {}
    problems, ids = [], {}
    for n, node in enumerate(chain["nodes"]):
        where = "effect {}".format(n + 1)
        if not isinstance(node, dict) or node.get("type") not in EFFECTS:
            problems.append("{} has no effect type this HyperFrames knows ({}); use one of {}".format(
                where, str(node.get("type") if isinstance(node, dict) else node)[:30], ", ".join(EFFECTS)))
            continue
        kind, spec = node["type"], EFFECTS[node["type"]]
        where = "effect {} ({})".format(n + 1, kind)
        extra = set(node) - NODE_KEYS
        if extra:
            problems.append("{} has keys HyperFrames doesn't read: {}".format(where, ", ".join(sorted(extra))[:80]))
        if node.get("fromCarve"):
            problems.append("{} says fromCarve: only the carve may write that".format(where))
        ident = node.get("id")
        if ident is not None:
            if not isinstance(ident, str) or not ident:
                problems.append("{} has an id that isn't a word".format(where))
            elif ident in ids:
                problems.append("two effects have the id \"{}\"".format(ident[:30]))
            else:
                ids[ident] = kind
        params = node.get("params") or {}
        if not isinstance(params, dict):
            problems.append("{}'s params must be an object".format(where))
            continue
        for key, value in params.items():
            if key not in spec:
                problems.append("{} has no parameter \"{}\" (it has {})".format(where, str(key)[:30], ", ".join(spec)))
            elif spec[key][0] == "enum":
                if str(value) not in spec[key][1]:
                    problems.append("{}'s {} is one of {}".format(where, key, ", ".join(spec[key][1])))
            elif not _number(value) and not (isinstance(value, str) and _number(_float(value))):
                problems.append("{}'s {} must be a number".format(where, key))
            elif not spec[key][0] <= float(value) <= spec[key][1]:
                problems.append("{}'s {} is {} but goes from {} to {}".format(where, key, value, spec[key][0], spec[key][1]))
    return problems, ids


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def automation_problems(text, ids):
    """What is wrong with one data-automation value ([] when nothing). ids: the element's effects {id: type}."""
    try:
        lanes = json.loads(text)
    except ValueError as error:
        return ["its data-automation is not valid JSON ({})".format(str(error)[:80])]
    if not isinstance(lanes, dict) or lanes.get("version") != 1 or not isinstance(lanes.get("lanes"), list):
        return ['its data-automation must be {"version": 1, "lanes": [...]}']
    problems = []
    for n, lane in enumerate(lanes["lanes"]):
        where = "lane {}".format(n + 1)
        if not isinstance(lane, dict) or not isinstance(lane.get("target"), str):
            problems.append("{} has no target".format(where))
            continue
        target, low_high = lane["target"], None
        if target == "volume":
            low_high = VOLUME
        elif target == "rate":
            low_high = RATE
        else:
            parts = target.split(".")
            if len(parts) != 3 or parts[0] != "fx" or not parts[1] or not parts[2]:
                problems.append("{}'s target \"{}\" is volume, rate or fx.<effect id>.<parameter>".format(where, target[:40]))
                continue
            if parts[1] == "preset":
                continue
            kind = ids.get(parts[1])
            if kind is None:
                problems.append("{} moves effect \"{}\", which this element's data-fx-chain doesn't have".format(where, parts[1][:30]))
                continue
            spec = EFFECTS[kind].get(parts[2])
            if spec is None or spec[0] == "enum" or not spec[2]:
                problems.append("{} moves {}'s {}, which can't be moved (automate a gain before it)".format(where, kind, parts[2][:30]))
                continue
            low_high = spec[:2]
        points = lane.get("points")
        if not isinstance(points, list) or not points:
            problems.append("{} has no points".format(where))
            continue
        if len(points) > POINTS_MOST:
            problems.append("{} has {} points; at most {}".format(where, len(points), POINTS_MOST))
        for p in points:
            if not isinstance(p, dict) or not _number(p.get("t")) or not _number(p.get("v")) or p["t"] < 0:
                problems.append("{} has a point that isn't {{\"t\": seconds from the clip's start, \"v\": value}}".format(where))
                break
            if low_high and not low_high[0] <= p["v"] <= low_high[1]:
                problems.append("{} goes to {} but {} goes from {} to {}".format(where, p["v"], target, *low_high))
                break
    return problems


def check(page, name="index.html"):
    """Every problem with the sound attributes of one page, each with its element: [] when there is none."""
    problems = []
    ids_of_page = None
    for found, tag in tags(page or "", TAG_START):
        ident = attr(tag, "id")
        label = "{} <{}{}>".format(name, found.group(1).lower(), ' id="{}"'.format(ident[:40]) if ident else "")
        chain, automation, carve = attr(tag, "data-fx-chain"), attr(tag, "data-automation"), attr(tag, "data-fx-carve")
        ids = {}
        if chain is not None:
            said, ids = chain_problems(chain)
            problems += ["{}: {}".format(label, p) for p in said]
        if automation is not None:
            problems += ["{}: {}".format(label, p) for p in automation_problems(automation, ids)]
        if carve is not None:
            try:
                if not isinstance(json.loads(carve), dict):
                    raise ValueError
            except ValueError:
                problems.append("{}: its data-fx-carve is not a JSON object".format(label))
        volume = attr(tag, "data-volume")
        if volume is not None and not (_float(volume) is not None and VOLUME[0] <= _float(volume) <= VOLUME[1]):
            problems.append("{}: data-volume is from 0 to 3.98 (1 is as recorded)".format(label))
        duck = attr(tag, "data-duck-under")
        if duck is not None:
            if automation is not None and '"volume"' in automation:
                problems.append("{}: it has its own volume lane and data-duck-under; keep one".format(label))
            if ids_of_page is None:   # read once for the page, not once a tag
                ids_of_page = set(IDS.findall(page))
            if duck not in ids_of_page:
                problems.append("{}: data-duck-under names \"{}\", which no element of this page is".format(label, duck[:40]))
    return problems


# ---------------------------------------------------------------------------------------------- music under a voice

DUCK_LEVEL = 0.35     # where the bed dips while the voice speaks
DUCK_FALL = 0.25      # seconds the dip takes, ending as the voice starts
DUCK_RISE = 0.5       # seconds the bed takes to come back after the voice


def duck_lane(runs, bed_start, bed_length, level=DUCK_LEVEL, fall=DUCK_FALL, rise=DUCK_RISE):
    """A volume lane (HyperFrames' data-automation) that holds the bed at 1 and dips it to `level` over every run of the
    voice [[s, e], ...] (seconds of the film), times from the bed's own start; runs closer than fall + rise are one dip.
    Returns the attribute's JSON, or None when the voice never plays over the bed."""
    spans = []
    for s, e in sorted((float(s) - bed_start, float(e) - bed_start) for s, e in runs):
        if e <= 0 or s >= bed_length:
            continue
        s, e = max(0.0, s), min(bed_length, e)
        if spans and s - spans[-1][1] < fall + rise:
            spans[-1][1] = max(spans[-1][1], e)
        else:
            spans.append([s, e])
    if not spans:
        return None
    points = [{"t": 0, "v": 1}]
    for s, e in spans:
        down = max(0.0, s - fall)
        if down > points[-1]["t"]:
            points.append({"t": round(down, 3), "v": 1})
        points.append({"t": round(max(s, down + 0.01), 3), "v": level})
        points.append({"t": round(e, 3), "v": level})
        points.append({"t": round(min(bed_length, e + rise), 3), "v": 1})
    clean = []
    for p in points:
        if clean and p["t"] <= clean[-1]["t"]:
            clean[-1] = p if p["t"] == clean[-1]["t"] else clean[-1]
            continue
        clean.append(p)
    return json.dumps({"version": 1, "lanes": [{"target": "volume", "points": clean[:POINTS_MOST]}]})


def _seconds(tag, name, default=0.0):
    value = _float(attr(tag, name))
    return value if value is not None else default


VOICE_SRC = re.compile(r"^(?:\./)?assets/([A-Za-z0-9][A-Za-z0-9_-]{0,60}\.[A-Za-z0-9]{2,5})$")


def voice_file(project, src):
    """The file of a voice a bed ducks under: only assets/<a media name> of the staged project itself, resolved inside
    it. Anything else (a link, a rooted or drive path, a share \\\\host\\..., backslashes, an entity that decodes to one)
    is None: nothing off the project is ever read."""
    found = VOICE_SRC.match(src or "")
    if not found:
        return None
    root = project.resolve()
    path = (root / "assets" / found.group(1)).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


async def apply_ducks(project):
    """In a staged project: every element with data-duck-under="<voice id>" gets its volume lane, made from where the
    voice's own file (assets/<name>) has sound. Returns notes, one a duck."""
    from . import film

    notes = []
    for page in project.rglob("*.html"):
        if page.relative_to(project).parts[0] == "lib":
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        if "data-duck-under" not in text:
            continue
        found_tags = [tag for _, tag in tags(text, TAG_START)]
        by_id = {attr(tag, "id"): tag for tag in found_tags if attr(tag, "id")}
        for bed in found_tags:
            voice_id = attr(bed, "data-duck-under")
            if voice_id is None:
                continue
            voice = by_id.get(voice_id)
            source = voice_file(project, attr(voice, "src") if voice else None)
            if source is None:
                notes.append("{}: the voice \"{}\" has no file here, so the music was not dipped".format(page.name, voice_id[:40]))
                continue
            voice_start, voice_from = _seconds(voice, "data-start"), _seconds(voice, "data-media-start")
            voice_length = _seconds(voice, "data-duration", 3600.0)
            runs = (await film.speech_runs(source, [[voice_from, voice_from + voice_length]]))[0]
            runs = [[voice_start + s - voice_from, voice_start + e - voice_from] for s, e in runs]
            level = min(1.0, max(0.0, _seconds(bed, "data-duck-level", DUCK_LEVEL)))
            lane = duck_lane(runs, _seconds(bed, "data-start"), _seconds(bed, "data-duration", 3600.0), level)
            if lane is None:
                continue
            new = re.sub(r"\s*\bdata-duck-(?:under|level)\s*=\s*(?:\"[^\"]*\"|'[^']*')", "", bed)
            new = new[:-1].rstrip("/").rstrip() + ' data-automation="{}"'.format(html.escape(lane, quote=True)) + (" />" if bed.rstrip().endswith("/>") else ">")
            text = text.replace(bed, new, 1)
            notes.append("{}: \"{}\" dips to {:g} under \"{}\" {} time{}".format(
                page.name, attr(bed, "id") or "the music", level, voice_id[:40], len(json.loads(lane)["lanes"][0]["points"]) // 3,
                "" if len(json.loads(lane)["lanes"][0]["points"]) // 3 == 1 else "s"))
        page.write_text(text, encoding="utf-8")
    return notes


# ---------------------------------------------------------------------------------------------- beats for library items

def beats_values(item, found, start=0.0, duration=None):
    """The values a library item's beat variables take from a beats analysis (detect.beats: {"tempo", "beats"}): a
    "beats" string variable gets the beat times inside the item's span, from its own start; an "interval" or "bpm"
    number variable the beat's length or the tempo, kept in its own range. {} when the item has none."""
    beats = [float(b) for b in found.get("beats") or [] if _number(b)]
    tempo = float(found.get("tempo") or 0)
    end = start + float(duration) if duration else float("inf")
    out = {}
    for v in item["variables"]:
        ident, kind = v.get("id", ""), v.get("type")
        if ident.lower() == "beats" and kind == "string":
            inside = [round(b - start, 3) for b in beats if start <= b < end]
            if inside:
                out[ident] = ",".join("{:g}".format(b) for b in inside[:200])
        elif ident.lower() in ("interval", "bpm", "tempo") and kind == "number" and tempo > 0:
            value = 60.0 / tempo if ident.lower() == "interval" else tempo
            low, high = v.get("min"), v.get("max")
            value = min(float(high), value) if high is not None else value
            value = max(float(low), value) if low is not None else value
            out[ident] = round(value, 3)
    return out


# ---------------------------------------------------------------------------------------------- one clip's loudness

LOUDNESS_TARGETS = {-14: "the social apps", -16: "podcasts and the web", -23: "broadcast (EBU R128)"}


async def level(source, target, loudness=-14):
    """A clip or a sound levelled to `loudness` LUFS (true peak -1.5 dB), the picture copied. Returns
    {"file", "kind", "seconds", "width", "height"}; a sound comes out as .m4a."""
    from . import media

    found = await media.probe(source)
    if not found["audio"]:
        raise media.MediaError("It has no sound to level.")
    filt = "loudnorm=I={}:TP=-1.5:LRA=11,aresample=48000".format(int(loudness))
    if found["width"]:
        await media._ffmpeg("-loglevel", "error", "-i", source, "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", filt,
                            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", target)
        kind, out = "video", target
    else:
        out = target.with_suffix(".m4a")
        await media._ffmpeg("-loglevel", "error", "-i", source, "-map", "0:a:0", "-af", filt, "-c:a", "aac", "-b:a", "192k", out)
        kind = "audio"
    made = await media.probe(out)
    return {"file": out, "kind": kind, "seconds": made["seconds"], "width": made["width"], "height": made["height"]}


# ---------------------------------------------------------------------------------------------- long pauses cut

def keep_spans(words, length, longest=0.7, keep=0.15):
    """The stretches of the clip to keep, [[a, b], ...]: everything but the pauses between words longer than `longest`
    seconds, of which `keep` seconds stay on each side (and a long silence before the first word or after the last, of
    which `keep` stays next to the word)."""
    spans, at = [], 0.0
    edges = [(w["start"], w["end"]) for w in words]
    gaps = [(a[1], b[0]) for a, b in zip(edges, edges[1:])]
    cuts = [(s + keep, e - keep) for s, e in gaps if e - s > longest]
    if edges[0][0] > longest:                       # before the first word and after the last: keep `keep` only
        cuts.insert(0, (0.0, edges[0][0] - keep))
    if length - edges[-1][1] > longest:
        cuts.append((edges[-1][1] + keep, length))
    for s, e in cuts:
        if s > at:
            spans.append([round(at, 3), round(s, 3)])
        at = max(at, e)
    if length > at:
        spans.append([round(at, 3), round(length, 3)])
    return [s for s in spans if s[1] - s[0] > 0.02]


def moved(words, spans):
    """The words with their times on the cut clip, and the cut clip's length. Every word is kept: one whose middle
    falls in a cut (it can't, with the transcript's own times, but a word may be timed into a pause) goes to the edge
    of the cut, as a word of a moment."""
    out, offset, starts = [], 0.0, []
    for a, b in spans:
        starts.append(offset)
        offset += b - a

    def at(t):   # a time of the source on the cut clip; a time inside a cut is the cut's edge
        for (a, b), new in zip(spans, starts):
            if t < a:
                return new
            if t <= b:
                return new + (t - a)
        return offset

    for w in words:
        start, end = round(at(w["start"]), 3), round(at(w["end"]), 3)
        out.append({"word": w["text"], "start": start, "end": round(max(end, start + 0.04) if end - start < 0.04 and start + 0.04 <= offset
                                                                 else end, 3)})
    return out, round(offset, 3)


async def cut_pauses(source, transcript_text, target, longest=0.7, keep=0.15, work=None):
    """The clip (or sound) with its long pauses cut, and its transcript moved along: the cut file, the transcript's
    JSON (as the Transcribe workflow writes it, every word with its new time) and its SRT. Returns what edits.run files."""
    import tempfile
    from pathlib import Path
    from . import captions, media

    words = captions.words_of(transcript_text)
    found = await media.probe(source)
    length = found["seconds"]
    if length <= 0:
        raise media.MediaError("The clip can't be read.")
    spans = keep_spans(words, length, longest, keep)
    if not spans:
        raise media.MediaError("Nothing would be left of the clip.")
    picture = bool(found["width"])
    out = target if picture else target.with_suffix(".m4a")
    if work:
        Path(work).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, ignore_cleanup_errors=True) as tmp:
        parts, labels = [], []
        for n, (a, b) in enumerate(spans):
            if picture:
                parts.append("[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{n}];".format(a=a, b=b, n=n))
            if found["audio"]:
                parts.append("[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{n}];".format(a=a, b=b, n=n))
            labels.append(("[v{}]".format(n) if picture else "") + ("[a{}]".format(n) if found["audio"] else ""))
        graph = "".join(parts) + "".join(labels) + "concat=n={}:v={}:a={}".format(len(spans), int(picture), int(found["audio"])) + \
            ("[v]" if picture else "") + ("[a]" if found["audio"] else "")
        script = Path(tmp) / "cut.txt"
        script.write_text(graph, encoding="utf-8")
        maps = (["-map", "[v]"] if picture else []) + (["-map", "[a]"] if found["audio"] else [])
        codecs = (["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"] if picture else []) + \
            (["-c:a", "aac", "-b:a", "192k"] if found["audio"] else [])
        await media._ffmpeg("-loglevel", "error", "-i", source, "-/filter_complex", script, *maps, *codecs,
                            "-movflags", "+faststart", out, limit=3600)
    new_words, new_length = moved(words, spans)
    shown = captions.cues([{"text": w["word"], "start": w["start"], "end": w["end"]} for w in new_words],
                          captions.groups([{"text": w["word"], "start": w["start"], "end": w["end"]} for w in new_words]))
    given = json.loads(transcript_text)
    data = {"language": given.get("language") if isinstance(given, dict) else None,
            "segments": [{"start": a, "end": b, "speaker": "", "text": t} for a, b, t in shown], "words": new_words,
            "cut_from": {"pauses_longer_than": longest, "kept_each_side": keep, "spans": spans}}
    transcript_file, srt_file = target.with_name(target.stem + "_transcript.json"), target.with_name(target.stem + "_captions.srt")
    vtt_file = target.with_name(target.stem + "_captions.vtt")
    transcript_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    srt_file.write_text(captions.srt(shown), encoding="utf-8")
    vtt_file.write_text(captions.vtt(shown), encoding="utf-8")
    made = await media.probe(out)
    return {"seconds": made["seconds"], "width": made["width"], "height": made["height"],
            "files": [out, transcript_file, srt_file, vtt_file],
            "each": [{"_kind": "video" if picture else "audio"}, {"_kind": "text", "_name": "Transcript, pauses cut"},
                     {"_kind": "text", "_name": "Captions (SRT), pauses cut"}, {"_kind": "text", "_name": "Captions (VTT), pauses cut"}],
            "cut_seconds": round(length - new_length, 2), "kept": len(spans)}
