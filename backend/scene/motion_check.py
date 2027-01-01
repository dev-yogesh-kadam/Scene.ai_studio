"""Task 62: checks by code on every motion render, free (no model).

After HyperFrames renders a page or a project, the staged page is measured in HyperFrames' own Chrome at some
moments (motion_probe.mjs: each visible line of words, its box and size, and two pictures: as drawn, and with the
letters see-through) and the video's frames are read with ffmpeg. The faults found, each with its time and in one
line, go back with the render (its "checks"): P0 must be fixed, P1 should be.

| Check                          | Fault when                                                                       | P |
| Cut off                        | a line of words leaves the frame                                                 | 0 |
| Safe area                      | in a 9:16 frame, a line enters the top 12 %, bottom 15 % or right 10 %           | 1 |
| Too small                      | a line under 4 % of the frame's width tall (below ~14 px on a 360 px phone)      | 1 |
| Contrast                       | under 4.5:1 for a line under 8 % of the width tall, under 3:1 above              | 1 |
| Still too long                 | no pixel change for more than 1.2 s                                              | 1 |
| Empty                          | a blank or one-colour frame anywhere except a planned fade                       | 0 |
| Missing media                  | a picture, clip or file the page names that did not load                         | 0 |
| Words differ, Wrong frame      | from the spec (motion_spec.differences), added by the caller                     | 0 |

A line in motion (coming in, going out) is not a fault at one moment: a geometry, size or contrast fault counts when
the same line has it at two sampled moments or at the last one (the held lockup), and contrast is read only where the
line is fully drawn (not mid-fade).
"""

import asyncio
import json
import re
import tempfile
from pathlib import Path

from . import hfqueue, media

PROBE = Path(__file__).with_name("motion_probe.mjs")
PROBE_TIMEOUT = 120          # seconds the measuring may take
MOMENTS_3S = (0.0, 0.4, 0.9, 1.5, 2.1, 2.85)   # the default moments of a 3 s ending (Task 62 Part 2)
SAMPLES = 9                  # moments measured besides the spec's, spread over the piece
SAMPLES_MOST = 16
SAFE_9_16 = {"top": 0.12, "bottom": 0.15, "right": 0.10}
SMALL = 0.04                 # of the frame's width
BIG_LINE = 0.08              # of the frame's width: above it, large text
CONTRAST_SMALL, CONTRAST_LARGE = 4.5, 3.0
FREEZE = 1.2                 # seconds
FREEZE_NOISE = 0.001         # ffmpeg freezedetect's noise (-60 dB)
FADE = 0.6                   # seconds at the start or end where a planned fade may be blank
FRAME_STEP = 0.2             # seconds between the frames read for blanks
FFMPEG_EACH = 20             # seconds one ffmpeg call of the checks may take
FRAMES_MOST = 120
BLANK_SPREAD, BLANK_EDGE = 0.5, 6   # as motion.BLANK_SPREAD / BLANK_EDGE: one flat colour, nothing drawn
TOLERANCE = 2                # pixels a box may pass an edge
STILL_BOX = 4                # pixels a line's box may move between two moments and still be standing (not flying in)
QUEUE_WAIT = 90              # seconds the measuring may wait for its turn in the machine's queue, then it is left out
FULL = 0.9                   # opacity at which a line is fully drawn (contrast read)
STRIP_FRAME = 270            # pixels: the width of one frame of the review strip
CHECKS_MOST = 20
P0 = ("cut off", "empty", "words differ", "missing media", "wrong frame")


# ---------------------------------------------------------------------------------------------- moments

def moments(spec_moments, seconds):
    """The moments to look at: the spec's (numbers, or "1.5 s", or {"at": ...}), else MOMENTS_3S spread over the length.
    Kept inside the piece, each once, in order."""
    out = []
    for value in spec_moments if isinstance(spec_moments, (list, tuple)) else []:
        value = value.get("at") if isinstance(value, dict) else value
        found = re.search(r"\d+(?:\.\d+)?", str(value)) if not isinstance(value, (int, float)) or isinstance(value, bool) else None
        number = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else float(found.group()) if found else None
        if number is not None:
            out.append(number)
    if not out:
        out = [t * (seconds / 3.0) for t in MOMENTS_3S] if seconds else list(MOMENTS_3S)
    end = max(0.0, (seconds or 3.0) - 1 / 30)
    return sorted({round(min(max(0.0, t), end), 3) for t in out})


def sample_times(seconds, spec_moments=None):
    """The moments measured: the spec's moments, and SAMPLES more spread over the piece, the last near its end."""
    seconds = max(0.1, float(seconds or 3.0))
    spread = [seconds * (k + 0.5) / SAMPLES for k in range(SAMPLES)] + [max(0.0, seconds - 1 / 30)]
    return sorted({round(t, 3) for t in moments(spec_moments, seconds) + spread})[:SAMPLES_MOST]


def clean(value):
    """The motion check's settings a render is given (api/film.py): {"moments": [seconds], "fade_in", "fade_out"}."""
    if not isinstance(value, dict):
        return None
    out = {"moments": [round(float(t), 3) for t in (value.get("moments") or [])[:12]
                       if isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= t <= 3600]}
    out.update({k: bool(value.get(k)) for k in ("fade_in", "fade_out")})
    limit = value.get("limit")
    if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
        out["limit"] = round(min(float(limit), 600.0), 1)   # seconds the checks may take (the piece's time left)
    return out


def fades(piece):
    """(fade in, fade out) a spec's piece plans: a fade (or a dip to black) named in its transition_in or hold."""
    said = lambda key: bool(re.search(r"\bfade|\bdip|black", str((piece or {}).get(key) or ""), re.IGNORECASE))
    return said("transition_in"), said("hold") or said("transition_out")


# ---------------------------------------------------------------------------------------------- pure checks

def luminance(rgb):
    def channel(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(float(c)) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _quote(text):
    text = " ".join(str(text or "").split())
    return "“{}”".format(text[:40] + ("…" if len(text) > 40 else ""))


def fault(p, check, at, line):
    return {"p": p, "check": check, "at": None if at is None else round(float(at), 2), "line": line}


def geometry(measured, width, height):
    """Cut off, safe area, too small and contrast faults of probe's measurements. measured: [{"at", "lines": [{"text",
    "x", "y", "w", "h", "size", "opacity", "contrast"?}]}] (contrast filled by contrast_of)."""
    portrait = width and height and abs(width / height - 9 / 16) < 0.02
    found = {}   # (check, text) -> [(at, line, p)]
    order = sorted({m["at"] for m in measured})
    last = order[-1] if order else None
    for moment in measured:
        at = moment["at"]
        step = order.index(at)
        for line in moment.get("lines") or []:
            x, y, w, h = (float(line.get(k) or 0) for k in ("x", "y", "w", "h"))
            text = line.get("text") or ""
            box = (x, y, w, h)
            if w < 2 or h < 2 or x + w <= 0 or y + h <= 0 or x >= width or y >= height:
                continue   # wholly off the frame: not drawn here (it comes in or has gone)
            out = [edge for edge, past in (("left", -x), ("top", -y), ("right", x + w - width), ("bottom", y + h - height))
                   if past > TOLERANCE]
            if out:
                found.setdefault(("cut off", text), []).append(
                    (step, box, at, "Cut off: {} leaves the frame at the {}.".format(_quote(text), " and ".join(out)), 0))
            elif portrait:
                bands = [name for name, inside in (
                    ("top 12 %", y < height * SAFE_9_16["top"] - TOLERANCE),
                    ("bottom 15 %", y + h > height * (1 - SAFE_9_16["bottom"]) + TOLERANCE),
                    ("right 10 %", x + w > width * (1 - SAFE_9_16["right"]) + TOLERANCE)) if inside]
                if bands:
                    found.setdefault(("safe area", text), []).append(
                        (step, box, at, "Safe area: {} enters the {} of the 9:16 frame (phone apps cover it).".format(_quote(text), " and ".join(bands)), 1))
            size = float(line.get("size") or 0)
            if size and size < width * SMALL:
                found.setdefault(("too small", text), []).append(
                    (step, box, at, "Too small: {} is {:.0f} px tall, under 4 % of the width ({:.0f} px); about {:.0f} px on a phone.".format(
                        _quote(text), size, width * SMALL, size * 360 / width), 1))
            seen = line.get("contrast")
            if seen and float(line.get("opacity") or 1) >= FULL:
                need = CONTRAST_LARGE if size >= width * BIG_LINE else CONTRAST_SMALL
                if seen < need:
                    found.setdefault(("contrast", text), []).append(
                        (step, box, at, "Contrast: {} is {:.1f}:1 on its ground; it needs {:g}:1.".format(_quote(text), seen, need), 1))
    out = []
    for (check, _), hits in found.items():
        final = next((h for h in hits if h[2] == last), None)   # on the last moment: the lockup
        held = next((b for a, b in zip(hits, hits[1:]) if b[0] == a[0] + 1 and
                     max(abs(u - v) for u, v in zip(a[1], b[1])) <= STILL_BOX), None)   # standing still at two moments in a row
        hit = final or held
        if hit:
            out.append(fault(hit[4], check, hit[2], hit[3]))
    return out


def blanks(frames, seconds, fade_in=False, fade_out=False):
    """Empty faults of [(at, blank?)]: a blank frame outside a planned fade; one line for each run of them."""
    out, run = [], None
    for at, blank in list(frames) + [(None, False)]:
        allowed = at is not None and ((fade_in and at <= FADE) or (fade_out and at >= seconds - FADE))
        if blank and not allowed:
            run = run or [at, at]
            run[1] = at
            continue
        if run:
            out.append(fault(0, "empty", run[0], "Empty: the frame is blank (one colour, nothing drawn){}.".format(
                " from {:g} s to {:g} s".format(run[0], run[1]) if run[1] > run[0] else "")))
            run = None
    return out


def freezes(spans, blank_at=()):
    """Still too long faults of ffmpeg's freezes [(start, length)] longer than FREEZE (a blank stretch is Empty's)."""
    out = []
    for start, length in spans:
        if length > FREEZE and not any(start - FRAME_STEP <= b <= start + length for b in blank_at):
            out.append(fault(1, "still too long", start, "Still too long: nothing moves for {:.1f} s from {:g} s; a held lockup "
                                                         "keeps some life (a slow drift, a light, a breath of scale).".format(length, start)))
    return out


def missing(media_names):
    return [fault(0, "missing media", None, "Missing media: {} did not load.".format(str(name)[:80])) for name in media_names][:4]


def ordered(faults):
    """P0 first, then by time; at most CHECKS_MOST."""
    return sorted(faults, key=lambda f: (f["p"], f["at"] if f["at"] is not None else -1))[:CHECKS_MOST]


def said(f):
    """One fault in one line: "must fix · 1.5 s · Cut off: ..."."""
    return "{} · {}{}".format("must fix" if f["p"] == 0 else "should fix", "{:g} s · ".format(f["at"]) if f.get("at") is not None else "", f["line"])


# ---------------------------------------------------------------------------------------------- measuring (Chrome, ffmpeg)

def contrast_of(measured):
    """Fill each fully drawn line's "contrast": its ground is the picture with the letters see-through (median under the
    box), its colour the pixels of the drawn picture that differ most from that ground."""
    from PIL import Image, ImageStat
    for moment in measured:
        try:
            shot, ground = Image.open(moment["shot"]).convert("RGB"), Image.open(moment["ground"]).convert("RGB")
        except (OSError, KeyError):
            continue
        with shot, ground:
            for line in moment.get("lines") or []:
                if float(line.get("opacity") or 1) < FULL:
                    continue
                box = (max(0, int(line["x"])), max(0, int(line["y"])), min(shot.width, int(line["x"] + line["w"])),
                       min(shot.height, int(line["y"] + line["h"])))
                if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                    continue
                under = ImageStat.Stat(ground.crop(box)).median
                raw = shot.crop(box).resize((min(64, box[2] - box[0]), min(32, box[3] - box[1]))).tobytes()
                drawn = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
                far = sorted(drawn, key=lambda p: -sum((p[i] - under[i]) ** 2 for i in range(3)))[:max(1, len(drawn) // 10)]
                ink = [sorted(p[i] for p in far)[len(far) // 2] for i in range(3)]
                if sum((ink[i] - under[i]) ** 2 for i in range(3)) < 9:
                    continue   # no letters drawn here (a see-through line): nothing to read
                line["contrast"] = round(ratio(ink, under), 2)
    return measured


async def measure(project, width, height, times, node, chrome, runtime, work):
    """Probe a staged project at `times`: {"times": [...], "media": [...]} or {"said": why it could not}."""
    out = Path(work) / "probe"
    out.mkdir(parents=True, exist_ok=True)
    try:
        async with asyncio.timeout(QUEUE_WAIT + PROBE_TIMEOUT + 10):
            return await _probe(out, project, width, height, times, node, chrome, runtime)
    except (TimeoutError, hfqueue.QueueBusy):
        return {"said": "the machine's queue was busy"}


async def _probe(out, project, width, height, times, node, chrome, runtime):
    async with hfqueue.turn("motion check"):
        process = await asyncio.create_subprocess_exec(
            node, str(PROBE), str(_package()), str(chrome), str(project),
            str(runtime), str(out), str(int(width)), str(int(height)), ",".join("{:g}".format(t) for t in times),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **_group())
        tied = hfqueue.bind(process.pid)
        try:
            output, _ = await asyncio.wait_for(process.communicate(), PROBE_TIMEOUT)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            from .ffjob import stop
            await stop(process)   # this probe's own process (and its Chrome), by its handle
            if isinstance(error, asyncio.CancelledError):
                raise
            return {"said": "the page could not be measured in time"}
        finally:
            tied.close()
    try:
        found = json.loads(next(l for l in reversed(output.decode("utf-8", "replace").splitlines()) if l.startswith("{")))
        if not isinstance(found, dict):
            raise ValueError
    except (ValueError, StopIteration):
        return {"said": "the measuring gave no answer"}
    if not found.get("ok"):
        return {"said": str(found.get("said") or "the page could not be measured")[:200]}
    return {"times": await asyncio.to_thread(contrast_of, found.get("times") or []), "media": found.get("media") or []}


def _package():
    from .motion import MOTION_DIR
    return MOTION_DIR / "package.json"


def _group():
    from .ffjob import own_group
    return own_group()


def _blank(path):
    from PIL import Image, ImageFilter, ImageStat
    with Image.open(path) as im:
        return max(ImageStat.Stat(im.convert("RGB")).stddev) < BLANK_SPREAD and \
            im.convert("L").filter(ImageFilter.FIND_EDGES).getextrema()[1] < BLANK_EDGE


async def video_faults(video, seconds, fade_in=False, fade_out=False):
    """Empty and Still too long faults of a rendered video (small frames, ffmpeg's freezedetect)."""
    step = max(FRAME_STEP, seconds / FRAMES_MOST)
    times = [round(k * step, 3) for k in range(int(seconds / step) + 1) if k * step < seconds - 0.02]
    frames = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, at in enumerate(times):
            target = Path(tmp) / "f{}.jpg".format(n)
            try:
                if await media.frame_at(video, at, target, width=160, limit=FFMPEG_EACH):
                    frames.append((at, await asyncio.to_thread(_blank, target)))
            except (media.MediaError, OSError):
                continue
    text = await media._ffmpeg("-i", str(video), "-an", "-vf", "freezedetect=n={}:d={}".format(FREEZE_NOISE, FREEZE), "-f", "null", "-",
                               check=False, limit=FFMPEG_EACH * 3)
    starts = [float(t) for t in re.findall(r"freeze_start: ([\d.]+)", text)]
    lengths = [float(t) for t in re.findall(r"freeze_duration: ([\d.]+)", text)]
    spans = list(zip(starts, lengths))
    if len(starts) > len(lengths):   # still frozen at the end: freezedetect gives no length for the last one
        spans.append((starts[-1], max(0.0, seconds - starts[-1])))
    blank_at = [at for at, blank in frames if blank]
    return blanks(frames, seconds, fade_in, fade_out) + freezes(spans, blank_at)


async def strip(video, times, target):
    """The review strip: the video's frames at `times` (6 for an ending) side by side, each with its time. Returns the
    target, or None."""
    from PIL import Image, ImageDraw
    pictures = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, at in enumerate(times[:8]):
            frame = Path(tmp) / "s{}.jpg".format(n)
            try:
                if await media.frame_at(video, at, frame, width=STRIP_FRAME, limit=FFMPEG_EACH):
                    with Image.open(frame) as im:
                        pictures.append((at, im.convert("RGB").copy()))
            except (media.MediaError, OSError):
                continue
    if not pictures:
        return None
    tall = max(p.height for _, p in pictures)
    sheet = Image.new("RGB", (len(pictures) * (STRIP_FRAME + 6) + 6, tall + 34), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for n, (at, picture) in enumerate(pictures):
        x = 6 + n * (STRIP_FRAME + 6)
        sheet.paste(picture, (x, 28))
        draw.text((x + 4, 8), "{:g} s".format(at), fill=(235, 235, 235))
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, quality=88)
    return Path(target)


async def run(project, video, width, height, seconds, settings, node, chrome, runtime, work, still_times=None, alpha=False):
    """Every check of a render: (faults ordered, what could not be checked or ""). project: the staged folder; video: the
    rendered file (None for stills); still_times: the stills' moments (a stills render measures those). alpha: a
    see-through render (WebM): its ground is not in it, so contrast, blanks and still stretches are not judged."""
    settings = settings or {}
    faults, skipped = [], ""
    times = still_times or sample_times(seconds, settings.get("moments"))
    if chrome and node and runtime and Path(runtime).is_file():
        found = await measure(project, width, height, times, node, chrome, runtime, work)
        if found.get("said"):
            skipped = "words not measured: " + found["said"]
        else:
            faults += [f for f in geometry(found["times"], width, height) if not (alpha and f["check"] == "contrast")]
            faults += missing(found["media"])
            if still_times and not alpha:   # stills: a blank still is Empty
                faults += blanks([(m["at"], await asyncio.to_thread(_blank, m["shot"])) for m in found["times"]],
                                 seconds or max(still_times) + 1, settings.get("fade_in"), settings.get("fade_out"))
    else:
        skipped = "words not measured: HyperFrames' Chrome is not here"
    if video is not None and seconds and not alpha:
        faults += await video_faults(video, seconds, settings.get("fade_in"), settings.get("fade_out"))
    return ordered(faults), skipped
